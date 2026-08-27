import importlib.util
import json
import pathlib
import shutil
import sys
import tempfile
import threading
import unittest
from unittest import mock


APP_PATH = pathlib.Path(__file__).parents[1] / "astro_file_organizer.py"
SPEC = importlib.util.spec_from_file_location("astro_file_organizer", APP_PATH)
app = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = app
SPEC.loader.exec_module(app)


def write_fits(path: pathlib.Path, **metadata) -> pathlib.Path:
    cards = ["SIMPLE  =                    T"]
    for key, value in metadata.items():
        fits_key = key.replace("_", "-")[:8].ljust(8)
        if isinstance(value, str):
            card = f"{fits_key}= '{value}'"
        else:
            card = f"{fits_key}= {str(value):>20}"
        cards.append(card)
    cards.append("END")
    payload = "".join(card.ljust(80)[:80] for card in cards).ljust(2880).encode("ascii")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    return path


class Var:
    def __init__(self, value=""):
        self.value = value
    def get(self):
        return self.value
    def set(self, value):
        self.value = value


class WorkerHarness:
    def __init__(self, output=""):
        self.output_var = Var(str(output))
        self.progress_var = Var()
        self.status_var = Var()
        self.items = []
        self.result = None
        self.stop_event = threading.Event()
    def after(self, _delay, callback):
        callback()
    def _scan_done(self, found):
        self.result = found
    def _scan_failed(self, error):
        raise AssertionError(error)
    def _organize_done(self, count, errors, operation):
        self.result = (count, errors, operation)
    def _prepare_stack_done(self, project, count, errors):
        self.result = (project, count, errors)
    def _smart_scan_done(self, found, device):
        self.result = (found, device)
    def _latest_log(self):
        logs = sorted((pathlib.Path(self.output_var.get()) / ".astro-organizer").glob("batch-*.json"), reverse=True)
        return logs[0] if logs else None
    def refresh_table(self):
        pass


class AstroOrganizerSimulation(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.temp.name)
        self.incoming = self.root / "NINA"
        self.library = self.root / "Organized Astrophotography"

    def tearDown(self):
        self.temp.cleanup()

    def make_realistic_library(self):
        specs = [
            ("Cygnus Loop", "2026-08-23", "SV220"),
            ("Cygnus Loop", "2026-09-10", "SV220"),
            ("Crescent Nebula", "2026-08-22", "SV220"),
            ("Andromeda Galaxy", "2026-08-23", "UV-IR Cut"),
        ]
        files = []
        for target, date, filter_name in specs:
            for n in range(12):
                files.append(write_fits(
                    self.incoming / date / target / "LIGHT" / f"{target}_{n:03}.fits",
                    IMAGETYP="LIGHT", OBJECT=target, DATE_OBS=f"{date}T22:30:00",
                    EXPTIME=60.0, GAIN=200, OFFSET=50, CCD_TEMP=-5.0,
                    FILTER=filter_name, INSTRUME="SV405CC",
                ))
        for kind, exposure in (("DARK", 60.0), ("FLAT", 4.0), ("DARKFLAT", 4.0)):
            for n in range(8):
                files.append(write_fits(
                    self.incoming / "Calibration" / kind / f"{kind}_{n:03}.fits",
                    IMAGETYP=kind, DATE_OBS="2026-08-23T17:00:00", EXPTIME=exposure,
                    GAIN=200, OFFSET=50, CCD_TEMP=-5.0, FILTER="SV220", INSTRUME="SV405CC",
                ))
        processed = self.incoming / "2026-08-23" / "Cygnus Loop" / "CygnusLoop_stack.tif"
        processed.parent.mkdir(parents=True, exist_ok=True)
        processed.write_bytes(b"processed-image")
        files.append(processed)
        return files

    def test_fits_metadata_and_classification(self):
        cases = [
            ("LIGHT", "Lights"), ("DARK", "Darks"), ("FLAT", "Flats"),
            ("DARKFLAT", "Dark Flats"), ("BIAS", "Bias"),
        ]
        for kind, expected in cases:
            path = write_fits(self.incoming / kind / f"frame_{kind}.fits", IMAGETYP=kind,
                              OBJECT="Cygnus Loop", DATE_OBS="2026-08-23T22:00:00",
                              GAIN=200, OFFSET=50, EXPTIME=60.0)
            item = app.scan_file(path, self.library)
            self.assertEqual(item.frame_type, expected)
            self.assertEqual(item.date, "2026-08-23")
            self.assertEqual(item.gain, "200")
            self.assertEqual(item.offset, "50")

    def test_calibration_folder_name_is_windows_safe_length(self):
        item = app.AstroFile("x", "x.fits", ".fits", 1, "", frame_type="Flats",
                             camera="Very Long Camera Model " * 10, gain="200", offset="50",
                             temperature="-5", exposure="4.0", filter_name="Very Long Filter " * 10)
        signature = app.calibration_signature(item)
        self.assertLessEqual(len(signature), 100)
        self.assertNotRegex(signature, r'[<>:"/\\|?*]')

    def test_target_sessions_share_one_target_folder(self):
        one = write_fits(self.incoming / "night1.fits", IMAGETYP="LIGHT", OBJECT="Cygnus Loop", DATE_OBS="2026-08-23T22:00:00")
        two = write_fits(self.incoming / "night2.fits", IMAGETYP="LIGHT", OBJECT="Cygnus Loop", DATE_OBS="2026-09-10T22:00:00")
        destinations = [pathlib.Path(app.scan_file(p, self.library).destination) for p in (one, two)]
        self.assertEqual(destinations[0].parts[-5:-3], ("Targets", "Cygnus Loop"))
        self.assertEqual(destinations[1].parts[-5:-3], ("Targets", "Cygnus Loop"))
        self.assertNotEqual(destinations[0].parts[-3], destinations[1].parts[-3])

    def test_processed_file_uses_target_parent_folder(self):
        path = self.incoming / "2026-08-23" / "Cygnus Loop" / "CygnusLoop_stack.tif"
        path.parent.mkdir(parents=True)
        path.write_bytes(b"processed")
        item = app.scan_file(path, self.library)
        self.assertEqual(item.frame_type, "Processed")
        self.assertEqual(item.target, "Cygnus Loop")
        self.assertIn(str(pathlib.Path("Targets") / "Cygnus Loop"), item.destination)

    def test_full_scan_and_output_exclusion(self):
        expected = self.make_realistic_library()
        nested_output = self.incoming / "Organized Astrophotography"
        write_fits(nested_output / "Targets" / "Should Not Scan.fits", IMAGETYP="LIGHT")
        harness = WorkerHarness(nested_output)
        app.OrganizerApp._scan_worker(harness, self.incoming, nested_output)
        self.assertEqual(len(harness.result), len(expected))
        counts = {}
        for item in harness.result:
            counts[item.frame_type] = counts.get(item.frame_type, 0) + 1
        self.assertEqual(counts["Lights"], 48)
        self.assertEqual(counts["Darks"], 8)
        self.assertEqual(counts["Flats"], 8)
        self.assertEqual(counts["Dark Flats"], 8)
        self.assertEqual(counts["Processed"], 1)

    def test_copy_is_repeat_safe(self):
        source = write_fits(self.incoming / "light.fits", IMAGETYP="LIGHT", OBJECT="Cygnus Loop", DATE_OBS="2026-08-23T22:00:00", GAIN=200)
        item = app.scan_file(source, self.library)
        harness = WorkerHarness(self.library)
        harness.items = [item]
        app.OrganizerApp._organize_worker(harness, "copy")
        self.assertEqual(harness.result[0], 1)
        rescanned = app.scan_file(source, self.library)
        self.assertEqual(rescanned.status, "Already organized")

    def test_existing_different_file_is_never_overwritten(self):
        source = write_fits(self.incoming / "light.fits", IMAGETYP="LIGHT", OBJECT="Cygnus Loop", DATE_OBS="2026-08-23T22:00:00")
        item = app.scan_file(source, self.library)
        destination = pathlib.Path(item.destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(b"different")
        harness = WorkerHarness(self.library); harness.items = [item]
        app.OrganizerApp._organize_worker(harness, "copy")
        self.assertEqual(destination.read_bytes(), b"different")
        self.assertTrue(destination.with_name("light (2).fits").exists())

    def test_multi_session_project_preserves_originals(self):
        originals = []
        target_root = self.library / "Targets" / "Cygnus Loop"
        for date in ("2026-08-23", "2026-09-10"):
            for n in range(5):
                originals.append(write_fits(target_root / date / "Lights" / f"light_{n}.fits", IMAGETYP="LIGHT", DATE_OBS=date))
        before = {p: p.read_bytes() for p in originals}
        harness = WorkerHarness(self.library)
        app.OrganizerApp._prepare_stack_worker(harness, self.library / "Targets", "Cygnus Loop", ["2026-08-23", "2026-09-10"], self.root / "Projects")
        project, count, errors = harness.result
        self.assertEqual(count, 10)
        self.assertFalse(errors)
        self.assertEqual(len(list((project / "Sessions").rglob("*.fits"))), 10)
        self.assertTrue((project / "session_manifest.csv").exists())
        self.assertTrue((project / "README - STACKING.txt").exists())
        self.assertEqual(before, {p: p.read_bytes() for p in originals})

    def test_move_log_can_restore_every_file(self):
        sources = [write_fits(self.incoming / f"light_{n}.fits", IMAGETYP="LIGHT", OBJECT="Crescent Nebula", DATE_OBS="2026-08-22") for n in range(3)]
        harness = WorkerHarness(self.library)
        harness.items = [app.scan_file(p, self.library) for p in sources]
        app.OrganizerApp._organize_worker(harness, "move")
        self.assertTrue(all(not p.exists() for p in sources))
        log = sorted((self.library / ".astro-organizer").glob("batch-*.json"))[-1]
        actions = json.loads(log.read_text())["actions"]
        for action in reversed(actions):
            original, organized = pathlib.Path(action["source"]), pathlib.Path(action["destination"])
            original.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(organized, original)
        self.assertTrue(all(p.exists() for p in sources))

    def test_copy_undo_removes_unchanged_copy(self):
        source = write_fits(self.incoming / "light.fits", IMAGETYP="LIGHT", OBJECT="Cygnus Loop", DATE_OBS="2026-08-23")
        harness = WorkerHarness(self.library)
        harness.items = [app.scan_file(source, self.library)]
        app.OrganizerApp._organize_worker(harness, "copy")
        destination = pathlib.Path(harness.items[0].destination)
        self.assertTrue(destination.exists())
        with mock.patch.object(app.messagebox, "askyesno", return_value=True), \
             mock.patch.object(app.messagebox, "showinfo"), \
             mock.patch.object(app.messagebox, "showwarning"):
            app.OrganizerApp.undo_last(harness)
        self.assertFalse(destination.exists())
        self.assertTrue(source.exists())
        self.assertEqual(harness.items[0].status, "Undone")

    def test_copy_undo_refuses_to_delete_modified_copy(self):
        source = write_fits(self.incoming / "light.fits", IMAGETYP="LIGHT", OBJECT="Cygnus Loop", DATE_OBS="2026-08-23")
        harness = WorkerHarness(self.library)
        harness.items = [app.scan_file(source, self.library)]
        app.OrganizerApp._organize_worker(harness, "copy")
        destination = pathlib.Path(harness.items[0].destination)
        destination.write_bytes(b"user edited this organized file")
        with mock.patch.object(app.messagebox, "askyesno", return_value=True), \
             mock.patch.object(app.messagebox, "showinfo"), \
             mock.patch.object(app.messagebox, "showwarning") as warning:
            app.OrganizerApp.undo_last(harness)
        self.assertTrue(destination.exists())
        self.assertTrue(warning.called)
        log = harness._latest_log()
        self.assertEqual(len(json.loads(log.read_text())["actions"]), 1)

    def test_cleanup_finds_only_extra_exact_duplicates(self):
        keeper = self.incoming / "session" / "image.tif"
        duplicate = self.incoming / "backup" / "image-copy.tif"
        different = self.incoming / "other" / "same-size.tif"
        for path, content in ((keeper, b"same astro bytes"), (duplicate, b"same astro bytes"), (different, b"different bytes!")):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        candidates, _ = app.analyze_cleanup(self.incoming)
        duplicates = [c for c in candidates if c.category == "Exact duplicate"]
        self.assertEqual(len(duplicates), 1)
        self.assertEqual(duplicates[0].size, len(b"same astro bytes"))
        self.assertIn("keeping", duplicates[0].reason)

    def test_cleanup_flags_intermediates_logs_empty_and_small_raw(self):
        files = {
            self.incoming / "registered" / "r_light.fit": b"x" * 2880,
            self.incoming / "stacking.log": b"log contents",
            self.incoming / "preview.png": b"image",
            self.incoming / "broken.fits": b"tiny",
            self.incoming / "empty.txt": b"",
        }
        for path, content in files.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        candidates, _ = app.analyze_cleanup(self.incoming)
        categories = {c.category for c in candidates}
        self.assertTrue({"Regenerable intermediate", "Old log", "Preview/thumbnail", "Possibly corrupt", "Empty file"}.issubset(categories))

    def test_cleanup_ignores_its_quarantine_folder(self):
        quarantined = self.incoming / "Cleanup Quarantine" / "old" / "duplicate.fits"
        original = self.incoming / "light.fits"
        for path in (quarantined, original):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"same")
        candidates, _ = app.analyze_cleanup(self.incoming)
        self.assertFalse(any(c.category == "Exact duplicate" for c in candidates))

    def test_rescan_preserves_target_from_existing_library_structure(self):
        path = self.incoming / "Targets" / "Soul Nebula" / "2026-02-28" / "Processed" / "Autosave.tif"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"processed")
        item = app.scan_file(path, self.library)
        self.assertEqual(item.target, "Soul Nebula")
        self.assertEqual(item.frame_type, "Processed")
        self.assertIn(str(pathlib.Path("Targets") / "Soul Nebula"), item.destination)

    def test_generated_processed_names_never_become_targets(self):
        cases = ["2024-08-24T18.56.02.png", "Autosave001.tif", "starless_Autosave.fit"]
        for name in cases:
            path = self.incoming / "Siril" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"processed-" + name.encode())
            item = app.scan_file(path, self.library)
            self.assertEqual(item.frame_type, "Needs Review", name)
            self.assertIn("not specific enough", item.review_reason)

    def test_delete_exact_duplicates_moves_only_extra_to_astro_trash(self):
        keeper = self.incoming / "Targets" / "M42" / "light.tif"
        duplicate = self.incoming / "backup" / "light-copy.tif"
        for path in (keeper, duplicate):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"identical astro image")
        candidates, _ = app.analyze_cleanup(self.incoming)
        trash, actions, errors = app.trash_exact_duplicates(self.incoming, candidates)
        self.assertFalse(errors)
        self.assertEqual(len(actions), 1)
        self.assertEqual(sum(path.exists() for path in (keeper, duplicate)), 1)
        self.assertTrue((trash / "duplicate_delete_manifest.json").exists())
        rescanned, _ = app.analyze_cleanup(self.incoming)
        self.assertFalse(any(c.category == "Exact duplicate" for c in rescanned))

    def test_smart_telescope_device_detection(self):
        self.assertEqual(app.detect_smart_device(pathlib.Path("E:/DWARF Mini/DCIM")), "DWARF Mini")
        self.assertEqual(app.detect_smart_device(pathlib.Path("E:/Seestar/MyWorks/M42")), "Seestar")
        self.assertEqual(app.detect_smart_device(pathlib.Path("E:/Vespera/Observations")), "Vaonis")
        self.assertEqual(app.detect_smart_device(pathlib.Path("E:/MysteryScope"), "DWARF 3"), "DWARF 3")

    def test_smart_standard_filename_is_readable_and_stable(self):
        item = app.AstroFile("x", "old.fits", ".fits", 1, "", frame_type="Lights", detected_type="Lights",
                             target="Cygnus Loop", date="2026-08-26", exposure="60.0", filter_name="Dual Band")
        name = app.smart_standard_name(item, "DWARF Mini", 7)
        self.assertEqual(name, "DWARF-Mini_Cygnus-Loop_2026-08-26_Light_60s_Dual-Band_0007.fits")

    def test_smart_import_preview_uses_existing_structure_and_standard_names(self):
        source_root = self.root / "Seestar" / "MyWorks" / "M 42"
        for n in range(3):
            write_fits(source_root / f"sub_{n}.fit", IMAGETYP="LIGHT", OBJECT="M 42",
                       DATE_OBS="2026-08-26T22:00:00", EXPTIME=10.0, GAIN=80, INSTRUME="Seestar S50")
        harness = WorkerHarness(self.library)
        app.OrganizerApp._smart_scan_worker(harness, source_root.parent.parent, self.library, "Auto-detect", "")
        found, device = harness.result
        self.assertEqual(device, "Seestar")
        self.assertEqual(len(found), 3)
        self.assertTrue(all(item.name.startswith("Seestar_M-42_2026-08-26_Light_10s_") for item in found))
        self.assertTrue(all(item.status == "Ready" for item in found))
        self.assertTrue(all(str(pathlib.Path("Targets") / "M 42") in item.destination for item in found))

    def test_snapshot_folder_is_routed_to_needs_review(self):
        path = write_fits(self.incoming / "2026-08-26" / "SNAPSHOT" / "snapshot.fits",
                          IMAGETYP="LIGHT", OBJECT="Cygnus Loop", DATE_OBS="2026-08-27T01:00:00")
        item = app.scan_file(path, self.library)
        self.assertEqual(item.frame_type, "Needs Review")
        self.assertEqual(item.detected_type, "Lights")
        self.assertIn("SNAPSHOT folder", item.review_reason)
        self.assertIn(str(pathlib.Path("Needs Review") / "Cygnus Loop" / "2026-08-26" / "Lights"), item.destination)

    def test_generic_and_contradictory_targets_need_review(self):
        generic = write_fits(self.incoming / "generic.fits", IMAGETYP="LIGHT", OBJECT="Target", DATE_OBS="2026-08-26")
        contradictory = write_fits(self.incoming / "contradictory.fits", IMAGETYP="LIGHT", OBJECT="Dark Frames", DATE_OBS="2026-08-26")
        generic_item = app.scan_file(generic, self.library)
        contradictory_item = app.scan_file(contradictory, self.library)
        self.assertEqual(generic_item.frame_type, "Needs Review")
        self.assertIn("Generic target", generic_item.review_reason)
        self.assertEqual(contradictory_item.frame_type, "Needs Review")
        self.assertIn("calibration data", contradictory_item.review_reason)

    def test_calibration_flatwizard_is_not_sent_to_review(self):
        path = write_fits(self.incoming / "flat.fits", IMAGETYP="FLAT", OBJECT="FlatWizard", DATE_OBS="2026-08-26")
        item = app.scan_file(path, self.library)
        self.assertEqual(item.frame_type, "Flats")
        self.assertFalse(item.review_reason)

    def test_local_session_folder_date_wins_over_utc_header(self):
        path = write_fits(self.incoming / "2026-08-26" / "LIGHT" / "late.fits",
                          IMAGETYP="LIGHT", OBJECT="Cygnus Loop", DATE_OBS="2026-08-27T03:15:00")
        item = app.scan_file(path, self.library)
        self.assertEqual(item.date, "2026-08-26")

    def test_stopped_chunk_copy_leaves_no_partial_file(self):
        source = self.incoming / "large.fit"
        destination = self.library / "large.fit"
        source.parent.mkdir(parents=True, exist_ok=True)
        destination.parent.mkdir(parents=True, exist_ok=True)
        source.write_bytes(b"astro" * 10000)
        stop = threading.Event(); stop.set()
        with self.assertRaises(app.StopRequested):
            app.copy_with_stop(source, destination, stop)
        self.assertTrue(source.exists())
        self.assertFalse(destination.exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
