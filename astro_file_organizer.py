from __future__ import annotations

import csv
import hashlib
import json
import os
import random
import re
import shutil
import threading
import tkinter as tk
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk


APP_NAME = "Astro File Organizer"
APP_VERSION = "0.7.1"
SUPPORTED = {".fits", ".fit", ".fts", ".xisf", ".tif", ".tiff", ".png", ".jpg", ".jpeg"}
RAW_EXTENSIONS = {".fits", ".fit", ".fts", ".xisf"}
PROCESSED_WORDS = {
    "stack", "stacked", "master", "integrated", "integration", "processed", "final",
    "stretch", "stretched", "graxpert", "siril", "starless", "stars", "denoise",
    "background", "gradient", "crop", "annotated", "spcc", "pcc"
}


class StopRequested(Exception):
    pass


def copy_with_stop(source: Path, destination: Path, stop_event: threading.Event | None = None) -> None:
    """Copy one file in chunks and remove any partial destination if stopped."""
    try:
        with source.open("rb") as src, destination.open("xb") as dst:
            while True:
                if stop_event and stop_event.is_set():
                    raise StopRequested()
                chunk = src.read(8 * 1024 * 1024)
                if not chunk:
                    break
                dst.write(chunk)
        shutil.copystat(source, destination)
    except Exception:
        try:
            if destination.exists():
                destination.unlink()
        except OSError:
            pass
        raise


@dataclass
class AstroFile:
    source: str
    name: str
    extension: str
    size: int
    modified: str
    frame_type: str = "Unknown"
    detected_type: str = "Unknown"
    target: str = "Unknown Target"
    date: str = "Unknown Date"
    exposure: str = ""
    gain: str = ""
    offset: str = ""
    temperature: str = ""
    filter_name: str = ""
    camera: str = ""
    destination: str = ""
    status: str = "Ready"
    review_reason: str = ""


@dataclass
class CleanupCandidate:
    path: str
    category: str
    reason: str
    size: int
    confidence: str = "Review"


def file_digest(path: Path, chunk_size: int = 1024 * 1024, stop_event: threading.Event | None = None) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(chunk_size):
            if stop_event and stop_event.is_set():
                raise StopRequested()
            digest.update(chunk)
    return digest.hexdigest()


def analyze_cleanup(root: Path, stop_event: threading.Event | None = None) -> tuple[list[CleanupCandidate], list[Path]]:
    """Read-only cleanup analysis. Exact duplicates are byte-hashed before reporting."""
    files: list[Path] = []
    empty_dirs: list[Path] = []
    for current, dirs, names in os.walk(root):
        if stop_event and stop_event.is_set():
            raise StopRequested()
        current_path = Path(current)
        dirs[:] = [d for d in dirs if d not in {"Cleanup Quarantine", "Astro Trash", ".astro-organizer"}]
        if not dirs and not names and current_path != root:
            empty_dirs.append(current_path)
        for name in names:
            path = current_path / name
            try:
                if path.is_file():
                    files.append(path)
            except OSError:
                continue

    candidates: list[CleanupCandidate] = []
    by_size: dict[int, list[Path]] = {}
    for path in files:
        try:
            size = path.stat().st_size
        except OSError:
            continue
        by_size.setdefault(size, []).append(path)
        lower = str(path).lower()
        suffix = path.suffix.lower()
        if size == 0:
            candidates.append(CleanupCandidate(str(path), "Empty file", "File contains zero bytes", size, "High"))
        elif suffix in RAW_EXTENSIONS and size < 2880:
            candidates.append(CleanupCandidate(str(path), "Possibly corrupt", "Raw image is smaller than one FITS header block", size, "Review"))
        elif suffix in {".seq", ".lst"} or any(part in lower for part in ("/process/", "\\process\\", "/registered/", "\\registered\\", "/calibrated/", "\\calibrated\\", "/converted/", "\\converted\\")):
            candidates.append(CleanupCandidate(str(path), "Regenerable intermediate", "Siril/stacking working file that can usually be recreated", size, "Review"))
        elif suffix in {".log", ".txt"} and ("log" in path.stem.lower() or suffix == ".log"):
            candidates.append(CleanupCandidate(str(path), "Old log", "Log file; review before quarantining", size, "Review"))
        elif suffix in {".jpg", ".jpeg", ".png"} and any(word in path.stem.lower() for word in ("preview", "thumbnail", "thumb", "screen")):
            candidates.append(CleanupCandidate(str(path), "Preview/thumbnail", "Likely regenerable preview image", size, "Review"))

    already = {c.path for c in candidates}
    for size, paths in by_size.items():
        if size == 0 or len(paths) < 2:
            continue
        hashes: dict[str, list[Path]] = {}
        for path in paths:
            try:
                hashes.setdefault(file_digest(path, stop_event=stop_event), []).append(path)
            except (OSError, PermissionError):
                continue
        for matching in hashes.values():
            if len(matching) < 2:
                continue
            keeper = sorted(matching, key=lambda p: (len(p.parts), str(p).lower()))[0]
            for duplicate in matching:
                if duplicate == keeper or str(duplicate) in already:
                    continue
                candidates.append(CleanupCandidate(str(duplicate), "Exact duplicate", f"Byte-for-byte match; keeping {keeper}", size, "High"))
                already.add(str(duplicate))
    candidates.sort(key=lambda c: (c.category, -c.size, c.path.lower()))
    return candidates, sorted(empty_dirs)


def trash_exact_duplicates(root: Path, candidates: list[CleanupCandidate]) -> tuple[Path, list[dict], list[str]]:
    """Move only hash-confirmed duplicate candidates into recoverable Astro Trash."""
    root_resolved = root.resolve()
    duplicates = [candidate for candidate in candidates if candidate.category == "Exact duplicate"]
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    trash = root / "Astro Trash" / f"Duplicates {stamp}"
    actions: list[dict] = []
    errors: list[str] = []
    reserved: set[str] = set()
    for candidate in duplicates:
        source = Path(candidate.path)
        try:
            source_resolved = source.resolve()
            if root_resolved != source_resolved and root_resolved not in source_resolved.parents:
                raise ValueError("File is outside the analyzed folder")
            relative = source_resolved.relative_to(root_resolved)
            destination = unique_destination(trash / relative, reserved)
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(source), str(destination))
            actions.append({"source": str(source), "destination": str(destination), "size": candidate.size, "reason": candidate.reason})
        except Exception as exc:
            errors.append(f"{source}: {exc}")
    if actions or errors:
        trash.mkdir(parents=True, exist_ok=True)
        (trash / "duplicate_delete_manifest.json").write_text(json.dumps({
            "created": datetime.now().isoformat(timespec="seconds"),
            "version": APP_VERSION,
            "action": "Moved exact duplicates to Astro Trash",
            "files": actions,
            "errors": errors,
        }, indent=2), encoding="utf-8")
    return trash, actions, errors


def clean_value(value: str) -> str:
    value = value.strip()
    if value.startswith("'"):
        value = value[1:].split("'", 1)[0]
    else:
        value = value.split("/", 1)[0].strip()
    return value.strip()


def read_fits_header(path: Path) -> dict[str, str]:
    """Read primary FITS cards only. Corrupt/unusual files safely return partial metadata."""
    result: dict[str, str] = {}
    try:
        with path.open("rb") as handle:
            read_bytes = 0
            while read_bytes < 1024 * 1024:
                block = handle.read(2880)
                if not block:
                    break
                read_bytes += len(block)
                for index in range(0, len(block), 80):
                    card = block[index:index + 80].decode("ascii", errors="ignore")
                    key = card[:8].strip().upper()
                    if key == "END":
                        return result
                    if len(card) > 9 and card[8] == "=" and key:
                        result[key] = clean_value(card[10:])
    except (OSError, PermissionError):
        pass
    return result


def first(header: dict[str, str], *keys: str, default: str = "") -> str:
    for key in keys:
        value = header.get(key)
        if value not in (None, ""):
            return str(value)
    return default


def safe_component(value: str, fallback: str) -> str:
    value = re.sub(r"[<>:\"/\\|?*\x00-\x1f]", "_", value.strip())
    value = re.sub(r"\s+", " ", value).strip(" .")
    return (value or fallback)[:100]


def normalize_date(raw: str, path: Path) -> str:
    # NINA session folders use the observer's local date. Prefer that over a
    # UTC DATE-OBS value that can roll into the next day during an evening run.
    for part in reversed(path.parts[:-1]):
        if re.fullmatch(r"20\d{2}-\d{2}-\d{2}", part):
            return part
    if raw:
        match = re.search(r"(19|20)\d{2}[-_/]\d{1,2}[-_/]\d{1,2}", raw)
        if match:
            parts = re.split(r"[-_/]", match.group(0))
            return f"{int(parts[0]):04d}-{int(parts[1]):02d}-{int(parts[2]):02d}"
    # NINA commonly embeds an ISO-like date in filenames/folders.
    match = re.search(r"(20\d{2})[-_](\d{2})[-_](\d{2})", str(path))
    if match:
        return "-".join(match.groups())
    return datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d")


def classify(path: Path, header: dict[str, str]) -> str:
    image_type = first(header, "IMAGETYP", "FRAME", "FRAMETYP", "OBSTYPE").lower()
    text = f"{path.stem} {' '.join(path.parts[-4:])}".lower()
    if any(word in image_type for word in ("darkflat", "dark flat", "flatdark")) or re.search(r"dark[-_ ]?flat", text):
        return "Dark Flats"
    if "bias" in image_type or re.search(r"(^|[-_ ])bias($|[-_ ])", text):
        return "Bias"
    if "flat" in image_type or re.search(r"(^|[-_ ])flats?($|[-_ ])", text):
        return "Flats"
    if "dark" in image_type or re.search(r"(^|[-_ ])darks?($|[-_ ])", text):
        return "Darks"
    if path.suffix.lower() not in RAW_EXTENSIONS or any(word in text for word in PROCESSED_WORDS):
        return "Processed"
    if "light" in image_type or "object" in image_type or re.search(r"(^|[-_ ])lights?($|[-_ ])", text):
        return "Lights"
    return "Lights"  # Raw astro files are overwhelmingly lights when no card exists.


def infer_target(path: Path, header: dict[str, str], frame_type: str) -> str:
    target = first(header, "OBJECT", "OBJNAME", "TARGET", "TARGNAME")
    if target and target.lower() not in {"light", "unknown", "object", "none"}:
        return safe_component(target, "Unknown Target")
    if frame_type not in {"Lights", "Processed"}:
        return "Calibration"
    # Preserve the target when rescanning a library the app already organized.
    # This prevents Autosave.tif or a timestamped PNG from becoming a new target.
    lowered_parts = [part.lower() for part in path.parts]
    for marker in ("targets", "needs review"):
        if marker in lowered_parts:
            index = lowered_parts.index(marker)
            if index + 1 < len(path.parts):
                structured_target = path.parts[index + 1].strip()
                if structured_target:
                    return safe_component(structured_target, "Unknown Target")
    # NINA and hand-organized sessions often put the reliable target name in a
    # parent folder even when TIFF/XISF files have no readable FITS OBJECT card.
    generic = {
        "light", "lights", "processed", "processing", "stack", "stacks", "stacked",
        "nina", "images", "imaging", "captures", "capture", "targets", "target",
    }
    immediate = path.parent.name.strip()
    parent_candidate = ""
    if immediate.lower() not in generic and not re.fullmatch(r"20\d{2}[-_]\d{2}[-_]\d{2}", immediate):
        parent_candidate = immediate
    elif immediate.lower() in {"light", "lights", "processed", "processing", "stack", "stacks", "stacked"}:
        grandparent = path.parent.parent.name.strip()
        if grandparent.lower() not in generic and not re.fullmatch(r"20\d{2}[-_]\d{2}[-_]\d{2}", grandparent):
            parent_candidate = grandparent
    if 2 <= len(parent_candidate) <= 60:
        return safe_component(parent_candidate, "Unknown Target")
    stem = re.sub(r"(?i)(light|stacked?|master|integrated|processed|final)", " ", path.stem)
    stem = re.sub(r"\b20\d{2}[-_]\d{2}[-_]\d{2}\b", " ", stem)
    stem = re.sub(r"\b\d+(?:\.\d+)?s\b|\bgain\s*\d+\b|\boffset\s*\d+\b", " ", stem, flags=re.I)
    stem = re.sub(r"[_-]+", " ", stem)
    stem = re.sub(r"\s+", " ", stem).strip()
    return safe_component(stem, "Unknown Target") if 2 <= len(stem) <= 60 else "Unknown Target"


def review_reason(path: Path, frame_type: str, target: str) -> str:
    if frame_type not in {"Lights", "Processed"}:
        return ""
    if any(part.lower() == "snapshot" for part in path.parts):
        return f"File is inside a SNAPSHOT folder; detected as {frame_type}"
    normalized = re.sub(r"[^a-z0-9]+", " ", target.lower()).strip()
    generic = {"snapshot", "target", "object", "unknown", "unknown target", "flatwizard", "flat wizard", "siril", "process", "processing", "autosave"}
    looks_generated = (normalized in generic or re.fullmatch(r"autosave\d*", normalized)
                       or re.fullmatch(r"20\d{2} \d{2} \d{2}t\d{2} \d{2} \d{2}", normalized)
                       or re.fullmatch(r"\d+(?:s|sec|seconds?)", normalized)
                       or normalized.startswith(("starless autosave", "starmask autosave", "starnet unsaved")))
    if looks_generated:
        return f"Generic target label '{target}' is not specific enough"
    if re.search(r"\b(dark|darks|dark frames|flat|flats|bias|calibration)\b", normalized):
        return f"Detected as {frame_type}, but target label '{target}' looks like calibration data"
    return ""


def scan_file(path: Path, output_root: Path) -> AstroFile:
    header = read_fits_header(path) if path.suffix.lower() in {".fits", ".fit", ".fts"} else {}
    detected_type = classify(path, header)
    target = infer_target(path, header, detected_type)
    reason = review_reason(path, detected_type, target)
    frame_type = "Needs Review" if reason else detected_type
    date = normalize_date(first(header, "DATE-OBS", "DATEOBS", "DATE"), path)
    item = AstroFile(
        source=str(path), name=path.name, extension=path.suffix.lower(),
        size=path.stat().st_size, modified=datetime.fromtimestamp(path.stat().st_mtime).isoformat(timespec="seconds"),
        frame_type=frame_type, detected_type=detected_type, target=target, date=date,
        exposure=first(header, "EXPTIME", "EXPOSURE"), gain=first(header, "GAIN", "EGAIN"),
        offset=first(header, "OFFSET", "BLKLEVEL"), temperature=first(header, "CCD-TEMP", "CCD_TEMP", "SENSOR-T"),
        filter_name=first(header, "FILTER", "FILTER1", "INSFLNAM"), camera=first(header, "INSTRUME", "CAMERA", "DETECTOR"),
        review_reason=reason
    )
    item.destination = str(build_destination(item, output_root))
    destination = Path(item.destination)
    # Copy mode preserves timestamps. Matching name, size, and timestamp lets a
    # later scan skip an exact prior copy instead of manufacturing (2), (3), etc.
    if same_file_version(path, destination):
        item.status = "Already organized"
    return item


def calibration_signature(item: AstroFile) -> str:
    parts = []
    if item.camera:
        parts.append(safe_component(item.camera, "Camera"))
    if item.gain:
        parts.append(f"Gain {safe_component(item.gain, 'Unknown')}")
    if item.offset:
        parts.append(f"Offset {safe_component(item.offset, 'Unknown')}")
    if item.temperature:
        parts.append(f"Temp {safe_component(item.temperature, 'Unknown')}C")
    if item.exposure:
        parts.append(f"{safe_component(item.exposure, 'Unknown')}s")
    if item.filter_name and item.frame_type == "Flats":
        parts.append(safe_component(item.filter_name, "No Filter"))
    return safe_component(" - ".join(parts), "Unspecified Settings")


def build_destination(item: AstroFile, output_root: Path) -> Path:
    if item.frame_type == "Lights":
        folder = output_root / "Targets" / safe_component(item.target, "Unknown Target") / item.date / "Lights"
    elif item.frame_type == "Processed":
        folder = output_root / "Targets" / safe_component(item.target, "Unknown Target") / item.date / "Processed"
    elif item.frame_type == "Needs Review":
        label = safe_component(item.target, "Uncertain")
        folder = output_root / "Needs Review" / label / item.date / safe_component(item.detected_type, "Unknown")
    else:
        folder = output_root / "Calibration Library" / item.frame_type / calibration_signature(item) / item.date
    return folder / item.name


def unique_destination(path: Path, reserved: set[str]) -> Path:
    candidate = path
    number = 2
    while str(candidate).lower() in reserved or candidate.exists():
        candidate = path.with_name(f"{path.stem} ({number}){path.suffix}")
        number += 1
    reserved.add(str(candidate).lower())
    return candidate


def same_file_version(first_path: Path, second_path: Path, tolerance_seconds: float = 2.0) -> bool:
    """Fast identity check for copies made with copy2, without hashing huge FITS files."""
    try:
        first_stat = first_path.stat()
        second_stat = second_path.stat()
        return (first_stat.st_size == second_stat.st_size
                and abs(first_stat.st_mtime - second_stat.st_mtime) <= tolerance_seconds)
    except (OSError, PermissionError):
        return False


def human_size(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024
    return str(size)


SMART_DEVICE_NAMES = {
    "Auto-detect": "Smart Telescope",
    "DWARF Mini": "DWARF Mini",
    "DWARF 3": "DWARF 3",
    "DWARF II": "DWARF II",
    "Seestar": "Seestar",
    "Vaonis": "Vaonis",
    "Other / Generic": "Smart Telescope",
}


def detect_smart_device(source: Path, selected: str = "Auto-detect") -> str:
    if selected != "Auto-detect":
        return SMART_DEVICE_NAMES.get(selected, selected)
    text = str(source).lower()
    if "dwarf" in text and "mini" in text:
        return "DWARF Mini"
    if "dwarf" in text and any(token in text for token in ("dwarf 3", "dwarf3", "dwarf_3")):
        return "DWARF 3"
    if "dwarf" in text:
        return "DWARF II"
    if any(token in text for token in ("seestar", "myworks", "emmc images")):
        return "Seestar"
    if any(token in text for token in ("vaonis", "vespera", "stellina", "hestia")):
        return "Vaonis"
    return "Smart Telescope"


def filename_component(value: str, fallback: str) -> str:
    cleaned = safe_component(value, fallback)
    cleaned = re.sub(r"\s+", "-", cleaned)
    return re.sub(r"-+", "-", cleaned).strip("-") or fallback


def smart_standard_name(item: AstroFile, device: str, sequence: int) -> str:
    target = item.target if item.target not in {"Calibration", "Unknown Target"} else item.frame_type
    frame = item.detected_type if item.frame_type == "Needs Review" else item.frame_type
    frame = {"Lights": "Light", "Darks": "Dark", "Flats": "Flat", "Dark Flats": "DarkFlat", "Bias": "Bias", "Processed": "Processed"}.get(frame, frame)
    parts = [filename_component(device, "Smart-Telescope"), filename_component(target, "Unknown"), item.date,
             filename_component(frame, "Frame")]
    if item.exposure:
        exposure = re.sub(r"\.0$", "", item.exposure)
        parts.append(f"{filename_component(exposure, 'Unknown')}s")
    if item.filter_name:
        parts.append(filename_component(item.filter_name, "Filter"))
    parts.append(f"{sequence:04d}")
    return "_".join(parts) + item.extension


class OrganizerApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title(f"{APP_NAME} {APP_VERSION}")
        self.geometry("1380x820")
        self.minsize(1000, 620)
        self.items: list[AstroFile] = []
        self.smart_import_active = False
        self.stop_event = threading.Event()
        self.source_var = tk.StringVar()
        self.output_var = tk.StringVar()
        self.mode_var = tk.StringVar(value="Copy files")
        self.search_var = tk.StringVar()
        self.type_var = tk.StringVar(value="All types")
        self.status_var = tk.StringVar(value="Choose an incoming folder to begin.")
        self.progress_var = tk.DoubleVar()
        self.configure(bg="#070d1b")
        self._style()
        self._build()
        self._load_settings()
        if Path(self.source_var.get()).is_dir() and self.output_var.get():
            self.status_var.set("Remembered folders loaded. Starting automatic scan…")
            self.after(450, self.start_scan)

    @staticmethod
    def _settings_path() -> Path:
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
        if base:
            return Path(base) / "AstroFileOrganizer" / "settings.json"
        return Path.home() / ".astro-file-organizer" / "settings.json"

    def _load_settings(self) -> None:
        try:
            values = json.loads(self._settings_path().read_text(encoding="utf-8"))
            self.source_var.set(values.get("source", ""))
            self.output_var.set(values.get("output", ""))
            # Always reopen in the non-destructive mode, even if the prior run moved files.
            self.mode_var.set("Copy files")
        except (OSError, ValueError, TypeError):
            pass

    def _save_settings(self) -> None:
        path = self._settings_path()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({
                "source": self.source_var.get().strip(),
                "output": self.output_var.get().strip(),
                "mode": self.mode_var.get(),
            }, indent=2), encoding="utf-8")
        except OSError:
            pass

    def _style(self) -> None:
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure(".", font=("Segoe UI", 10), background="#0b1326", foreground="#e6edf7")
        style.configure("TFrame", background="#0b1326")
        style.configure("Header.TFrame", background="#101c35")
        style.configure("Card.TFrame", background="#13213c")
        style.configure("Status.TFrame", background="#101c35")
        style.configure("TLabel", background="#0b1326", foreground="#e6edf7")
        style.configure("Title.TLabel", background="#101c35", font=("Segoe UI Semibold", 22), foreground="#f8fbff")
        style.configure("Subtitle.TLabel", background="#101c35", foreground="#91a4c3")
        style.configure("Muted.TLabel", foreground="#91a4c3")
        style.configure("Status.TLabel", background="#101c35", foreground="#b9c8df")
        style.configure("Stat.TLabel", background="#13213c", font=("Segoe UI Semibold", 18), foreground="#67e8f9")
        style.configure("CardLabel.TLabel", background="#13213c", foreground="#91a4c3")
        style.configure("TButton", padding=(13, 8), background="#1c2c49", foreground="#eaf2ff")
        style.map("TButton", background=[("active", "#294263"), ("disabled", "#142039")], foreground=[("disabled", "#61718b")])
        style.configure("Accent.TButton", background="#0891b2", foreground="white", font=("Segoe UI Semibold", 10))
        style.map("Accent.TButton", background=[("active", "#06b6d4")])
        style.configure("Danger.TButton", background="#b42335", foreground="white", font=("Segoe UI Semibold", 10))
        style.map("Danger.TButton", background=[("active", "#dc3545"), ("disabled", "#35202a")], foreground=[("disabled", "#745965")])
        # Explicit light field colors avoid Windows theme combinations that can
        # otherwise render white text on a white control background.
        style.configure("TCombobox", foreground="#000000", fieldbackground="#ffffff", background="#ffffff")
        style.map("TCombobox",
                  foreground=[("readonly", "#000000")],
                  fieldbackground=[("readonly", "#ffffff")],
                  selectforeground=[("readonly", "#000000")],
                  selectbackground=[("readonly", "#ffffff")])
        style.configure("TEntry", foreground="#000000", fieldbackground="#ffffff", background="#ffffff", insertcolor="#000000")
        style.map("TEntry",
                  foreground=[("!disabled", "#000000")],
                  fieldbackground=[("!disabled", "#ffffff")])
        style.configure("Treeview", rowheight=27, background="#ffffff", fieldbackground="#ffffff", foreground="#000000")
        style.configure("Treeview.Heading", background="#dbe7f5", foreground="#172033", font=("Segoe UI Semibold", 9), relief="flat")
        style.map("Treeview", background=[("selected", "#bfdbfe")], foreground=[("selected", "#000000")])

    def _build(self) -> None:
        outer = ttk.Frame(self, padding=18)
        outer.pack(fill="both", expand=True)
        self.star_header = tk.Canvas(outer, height=78, bg="#050b18", highlightthickness=0)
        self.star_header.pack(fill="x")
        self.star_header.bind("<Configure>", self._draw_star_header)

        paths = ttk.Frame(outer, style="Card.TFrame", padding=14)
        paths.pack(fill="x", pady=(14, 10))
        self._path_row(paths, 0, "Incoming folder", self.source_var, self.pick_source)
        self._path_row(paths, 1, "Organized library", self.output_var, self.pick_output)

        controls = ttk.Frame(outer)
        controls.pack(fill="x", pady=(0, 10))
        self.scan_button = ttk.Button(controls, text="Scan & Preview", style="Accent.TButton", command=self.start_scan)
        self.scan_button.pack(side="left")
        self.import_button = ttk.Button(controls, text="Import Smart Telescope", style="Accent.TButton", command=self.smart_telescope_import)
        self.import_button.pack(side="left", padx=(8, 0))
        self.organize_button = ttk.Button(controls, text="Organize Files", command=self.organize, state="disabled")
        self.organize_button.pack(side="left", padx=8)
        self.undo_button = ttk.Button(controls, text="Undo Last Batch", command=self.undo_last)
        self.undo_button.pack(side="left")
        self.stack_button = ttk.Button(controls, text="Prepare Multi-Session Stack", command=self.prepare_stack)
        self.stack_button.pack(side="left", padx=(8, 0))
        self.cleanup_button = ttk.Button(controls, text="Cleanup Analyzer", command=self.cleanup_analyzer)
        self.cleanup_button.pack(side="left", padx=(8, 0))
        self.stop_button = ttk.Button(controls, text="■  Stop", style="Danger.TButton", command=self.request_stop, state="disabled")
        self.stop_button.pack(side="left", padx=(8, 0))
        ttk.Separator(controls, orient="vertical").pack(side="left", fill="y", padx=12)
        ttk.Combobox(controls, textvariable=self.mode_var, values=["Move files", "Copy files"], state="readonly", width=13).pack(side="left")
        ttk.Button(controls, text="Export Report", command=self.export_report).pack(side="right")
        self.clear_button = ttk.Button(controls, text="Clear Current List", command=self.clear_current_list)
        self.clear_button.pack(side="right", padx=(0, 8))

        stats = ttk.Frame(outer)
        stats.pack(fill="x", pady=(0, 10))
        self.stats_labels = {}
        for key in ("Files", "Lights", "Calibration", "Processed", "Needs Review", "Total size"):
            card = ttk.Frame(stats, style="Card.TFrame", padding=(14, 9))
            card.pack(side="left", fill="x", expand=True, padx=(0, 8))
            value = ttk.Label(card, text="0", style="Stat.TLabel")
            value.pack(anchor="w")
            ttk.Label(card, text=key, style="CardLabel.TLabel").pack(anchor="w")
            self.stats_labels[key] = value

        filters = ttk.Frame(outer)
        filters.pack(fill="x", pady=(0, 7))
        ttk.Label(filters, text="Filter:").pack(side="left")
        search = ttk.Entry(filters, textvariable=self.search_var, width=35)
        search.pack(side="left", padx=6)
        search.bind("<KeyRelease>", lambda _e: self.refresh_table())
        combo = ttk.Combobox(filters, textvariable=self.type_var, values=["All types", "Lights", "Darks", "Flats", "Dark Flats", "Bias", "Processed", "Needs Review"], state="readonly", width=14)
        combo.pack(side="left")
        combo.bind("<<ComboboxSelected>>", lambda _e: self.refresh_table())
        ttk.Label(filters, text="Double-click a row to inspect metadata", style="Muted.TLabel").pack(side="right")

        table_frame = ttk.Frame(outer)
        table_frame.pack(fill="both", expand=True)
        cols = ("type", "target", "date", "exposure", "gain", "filter", "size", "review", "destination")
        self.tree = ttk.Treeview(table_frame, columns=cols, show="tree headings", selectmode="extended")
        self.tree.heading("#0", text="File")
        headings = {"type":"Type", "target":"Target", "date":"Date", "exposure":"Exposure", "gain":"Gain", "filter":"Filter", "size":"Size", "review":"Review reason", "destination":"Planned destination"}
        for col, title in headings.items():
            self.tree.heading(col, text=title)
        self.tree.column("#0", width=230, minwidth=150)
        self.tree.column("type", width=90, anchor="center")
        self.tree.column("target", width=160)
        self.tree.column("date", width=95, anchor="center")
        self.tree.column("exposure", width=75, anchor="center")
        self.tree.column("gain", width=65, anchor="center")
        self.tree.column("filter", width=100)
        self.tree.column("size", width=80, anchor="e")
        self.tree.column("review", width=260)
        self.tree.column("destination", width=340)
        ybar = ttk.Scrollbar(table_frame, orient="vertical", command=self.tree.yview)
        xbar = ttk.Scrollbar(table_frame, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=ybar.set, xscrollcommand=xbar.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        ybar.grid(row=0, column=1, sticky="ns")
        xbar.grid(row=1, column=0, sticky="ew")
        table_frame.rowconfigure(0, weight=1)
        table_frame.columnconfigure(0, weight=1)
        self.tree.bind("<Double-1>", self.show_details)

        bottom = ttk.Frame(outer, style="Status.TFrame", padding=(12, 9))
        bottom.pack(fill="x", pady=(10, 0))
        ttk.Progressbar(bottom, variable=self.progress_var, maximum=100, length=260, mode="determinate").pack(side="left")
        ttk.Label(bottom, textvariable=self.status_var, style="Status.TLabel").pack(side="left", padx=12)

    def _path_row(self, parent, row: int, label: str, variable: tk.StringVar, command) -> None:
        ttk.Label(parent, text=label, style="CardLabel.TLabel", width=17).grid(row=row, column=0, sticky="w", pady=4)
        ttk.Entry(parent, textvariable=variable).grid(row=row, column=1, sticky="ew", padx=8, pady=4)
        ttk.Button(parent, text="Browse…", command=command).grid(row=row, column=2, pady=4)
        parent.columnconfigure(1, weight=1)

    def _draw_star_header(self, _event=None) -> None:
        canvas = self.star_header
        width = max(canvas.winfo_width(), 900)
        height = max(canvas.winfo_height(), 78)
        canvas.delete("all")
        rng = random.Random(405)
        for _ in range(max(90, width // 9)):
            x, y = rng.randrange(width), rng.randrange(height)
            radius = rng.choice((1, 1, 1, 2))
            color = rng.choice(("#6f87ad", "#91b4e8", "#d9ecff", "#5fd7ee"))
            canvas.create_oval(x - radius, y - radius, x + radius, y + radius, fill=color, outline="")
        canvas.create_oval(width - 250, -130, width + 60, 170, fill="#0b3451", outline="", stipple="gray25")
        canvas.create_text(22, 27, anchor="w", text="✦  ASTRO FILE ORGANIZER", fill="#f5fbff", font=("Segoe UI Semibold", 21))
        canvas.create_text(24, 56, anchor="w", text="A safer deep-sky library for every session", fill="#8fa8c8", font=("Segoe UI", 10))
        canvas.create_text(width - 22, 40, anchor="e", text=f"VERSION {APP_VERSION}", fill="#67e8f9", font=("Segoe UI Semibold", 10))

    def pick_source(self) -> None:
        value = filedialog.askdirectory(title="Choose the folder containing astro files")
        if value:
            self.source_var.set(value)
            if not self.output_var.get():
                self.output_var.set(str(Path(value).parent / "Organized Astrophotography"))
            self._save_settings()

    def pick_output(self) -> None:
        value = filedialog.askdirectory(title="Choose the organized library folder", mustexist=False)
        if value:
            self.output_var.set(value)
            self._save_settings()

    def clear_current_list(self) -> None:
        """Reset only the on-screen scan state; never touch filesystem content."""
        self.items = []
        self.smart_import_active = False
        self.search_var.set("")
        self.type_var.set("All types")
        self.progress_var.set(0)
        self.refresh_table()
        self.organize_button.configure(state="disabled")
        self.status_var.set("Current list cleared. Choose or import another group of files.")

    def smart_telescope_import(self) -> None:
        win = tk.Toplevel(self)
        win.title("Smart Telescope Import")
        screen_width = win.winfo_screenwidth()
        screen_height = win.winfo_screenheight()
        window_width = min(820, max(700, screen_width - 100))
        window_height = min(760, max(640, screen_height - 120))
        x = max(20, (screen_width - window_width) // 2)
        y = max(20, (screen_height - window_height) // 2)
        win.geometry(f"{window_width}x{window_height}+{x}+{y}")
        win.minsize(min(700, window_width), min(620, window_height))
        win.transient(self)
        win.grab_set()
        body = ttk.Frame(win, padding=22)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="Smart Telescope Import", style="Title.TLabel").pack(anchor="w")
        ttk.Label(body, text="Connect by USB, choose an exported folder, or enter a Windows network share. The import is previewed before any file is copied.", style="Muted.TLabel", wraplength=660).pack(anchor="w", pady=(5, 18))

        ttk.Label(body, text="Telescope").pack(anchor="w")
        device_var = tk.StringVar(value="Auto-detect")
        ttk.Combobox(body, textvariable=device_var, values=list(SMART_DEVICE_NAMES), state="readonly").pack(fill="x", pady=(4, 14))

        ttk.Label(body, text="Device storage, export folder, or network path").pack(anchor="w")
        source_var = tk.StringVar()
        source_row = ttk.Frame(body)
        source_row.pack(fill="x", pady=(4, 8))
        ttk.Entry(source_row, textvariable=source_var).pack(side="left", fill="x", expand=True)
        def browse_source() -> None:
            choice = filedialog.askdirectory(title="Choose smart-telescope storage or export folder", parent=win)
            if choice:
                source_var.set(choice)
        ttk.Button(source_row, text="Browse…", command=browse_source).pack(side="left", padx=(8, 0))
        quick = ttk.Frame(body)
        quick.pack(fill="x", pady=(0, 14))
        ttk.Button(quick, text="Seestar direct Wi-Fi (10.0.0.1)", command=lambda: (device_var.set("Seestar"), source_var.set(r"\\10.0.0.1\EMMC Images"))).pack(side="left")
        ttk.Label(quick, text="Network shares may also be entered as \\\\DEVICE-IP\\Share", style="Muted.TLabel").pack(side="left", padx=10)

        ttk.Label(body, text="Target override (optional)").pack(anchor="w")
        target_var = tk.StringVar()
        ttk.Entry(body, textvariable=target_var).pack(fill="x", pady=(4, 5))
        ttk.Label(body, text="Use this only when the telescope files do not contain a trustworthy target name. It will not override calibration frames.", style="Muted.TLabel", wraplength=660).pack(anchor="w")

        notes = ttk.Frame(body, style="Card.TFrame", padding=12)
        notes.pack(fill="x", pady=(18, 14))
        ttk.Label(notes, text="DWARF Mini / 3 / II  •  Seestar  •  Vaonis  •  Generic smart telescopes", style="CardLabel.TLabel").pack(anchor="w")
        ttk.Label(notes, text="Files keep their original data and receive readable names such as DWARF-Mini_Cygnus-Loop_2026-08-26_Light_60s_0001.fits.", style="CardLabel.TLabel", wraplength=620).pack(anchor="w", pady=(3, 0))

        buttons = ttk.Frame(body)
        buttons.pack(fill="x")
        ttk.Button(buttons, text="Cancel", command=win.destroy).pack(side="right")
        def preview() -> None:
            source = Path(source_var.get().strip())
            output = Path(self.output_var.get().strip())
            if not source.is_dir():
                messagebox.showerror(APP_NAME, "The device or network folder is not currently accessible. Connect it, then choose or enter its storage folder.", parent=win)
                return
            if not str(output):
                messagebox.showerror(APP_NAME, "Choose your organized library on the main screen first.", parent=win)
                return
            try:
                source_resolved, output_resolved = source.resolve(), output.resolve()
                if (source_resolved == output_resolved or source_resolved in output_resolved.parents
                        or output_resolved in source_resolved.parents):
                    messagebox.showerror(APP_NAME, "Choose the telescope storage as the source, not the organized library.", parent=win)
                    return
            except OSError:
                pass
            win.destroy()
            self.mode_var.set("Copy files")
            self._begin_operation()
            self.status_var.set("Reading smart-telescope structure and metadata…")
            threading.Thread(target=self._smart_scan_worker, args=(source, output, device_var.get(), target_var.get().strip()), daemon=True).start()
        ttk.Button(buttons, text="Preview Smart Import", style="Accent.TButton", command=preview).pack(side="right", padx=8)

    def _smart_scan_worker(self, source: Path, output: Path, selected_device: str, target_override: str) -> None:
        try:
            device = detect_smart_device(source, selected_device)
            output_resolved = output.resolve()
            paths: list[Path] = []
            for path in source.rglob("*"):
                if self.stop_event.is_set():
                    break
                if not path.is_file() or path.suffix.lower() not in SUPPORTED:
                    continue
                try:
                    if output_resolved in path.resolve().parents:
                        continue
                except OSError:
                    pass
                paths.append(path)
            paths.sort(key=lambda path: str(path).lower())
            found: list[AstroFile] = []
            counters: dict[tuple[str, str, str, str], int] = {}
            for index, path in enumerate(paths, 1):
                if self.stop_event.is_set():
                    break
                try:
                    item = scan_file(path, output)
                    if target_override and item.detected_type in {"Lights", "Processed"}:
                        if item.frame_type == "Needs Review" or item.target in {"Unknown Target", "Snapshot", "Target", "Smart Telescope"}:
                            item.target = safe_component(target_override, "Unknown Target")
                            item.review_reason = review_reason(path, item.detected_type, item.target)
                            item.frame_type = "Needs Review" if item.review_reason else item.detected_type
                    if not item.camera:
                        item.camera = device
                    key = (item.target, item.date, item.detected_type, item.extension)
                    counters[key] = counters.get(key, 0) + 1
                    item.name = smart_standard_name(item, device, counters[key])
                    item.destination = str(build_destination(item, output))
                    item.status = "Already imported" if same_file_version(path, Path(item.destination)) else "Ready"
                    found.append(item)
                except (OSError, PermissionError) as exc:
                    found.append(AstroFile(str(path), path.name, path.suffix.lower(), 0, "", status=f"Skipped: {exc}"))
                if index % 20 == 0 or index == len(paths):
                    pct = index / max(len(paths), 1) * 100
                    self.after(0, lambda p=pct, i=index, t=len(paths): (self.progress_var.set(p), self.status_var.set(f"Preparing smart import: {i} of {t}")))
            self.after(0, lambda: self._smart_scan_done(found, device))
        except Exception as exc:
            error = str(exc)
            self.after(0, lambda e=error: self._scan_failed(e))

    def _smart_scan_done(self, found: list[AstroFile], device: str) -> None:
        self.items = found
        self.smart_import_active = True
        self.refresh_table()
        self._end_operation()
        self.progress_var.set(100 if found else 0)
        if self.stop_event.is_set():
            self.status_var.set(f"{device} import preview stopped safely after {len(found)} files. Nothing was copied.")
        else:
            self.status_var.set(f"{device} import preview ready: {len(found)} files with standardized names. Review, then click Organize Files.")

    def request_stop(self) -> None:
        self.stop_event.set()
        self.stop_button.configure(state="disabled")
        self.status_var.set("Stop requested — finishing the current safe step…")

    def _begin_operation(self) -> None:
        self.stop_event.clear()
        for button in (self.scan_button, self.import_button, self.organize_button, self.undo_button, self.stack_button, self.cleanup_button, self.clear_button):
            button.configure(state="disabled")
        self.stop_button.configure(state="normal")

    def _end_operation(self) -> None:
        self.stop_button.configure(state="disabled")
        self.scan_button.configure(state="normal")
        self.import_button.configure(state="normal")
        self.organize_button.configure(state="normal" if any(i.status == "Ready" for i in self.items) else "disabled")
        self.undo_button.configure(state="normal")
        self.stack_button.configure(state="normal")
        self.cleanup_button.configure(state="normal")
        self.clear_button.configure(state="normal")

    def start_scan(self) -> None:
        source = Path(self.source_var.get().strip())
        output = Path(self.output_var.get().strip())
        if not source.is_dir():
            messagebox.showerror(APP_NAME, "Choose a valid incoming folder first.")
            return
        if not str(output):
            messagebox.showerror(APP_NAME, "Choose an organized library folder first.")
            return
        try:
            if source.resolve() == output.resolve():
                messagebox.showerror(APP_NAME, "The incoming and organized folders must be different.")
                return
        except OSError:
            pass
        self._save_settings()
        self.smart_import_active = False
        self.items = []
        self.refresh_table()
        self.scan_button.configure(state="disabled")
        self.organize_button.configure(state="disabled")
        self._begin_operation()
        self.status_var.set("Finding supported files…")
        self.progress_var.set(0)
        threading.Thread(target=self._scan_worker, args=(source, output), daemon=True).start()

    def _scan_worker(self, source: Path, output: Path) -> None:
        try:
            output_resolved = output.resolve()
            paths = []
            for path in source.rglob("*"):
                if self.stop_event.is_set():
                    break
                if not path.is_file() or path.suffix.lower() not in SUPPORTED:
                    continue
                try:
                    if output_resolved in path.resolve().parents:
                        continue
                except OSError:
                    pass
                paths.append(path)
            total = len(paths)
            found = []
            for index, path in enumerate(paths, 1):
                if self.stop_event.is_set():
                    break
                try:
                    found.append(scan_file(path, output))
                except (OSError, PermissionError) as exc:
                    found.append(AstroFile(str(path), path.name, path.suffix.lower(), 0, "", status=f"Skipped: {exc}"))
                if index % 20 == 0 or index == total:
                    pct = index / max(total, 1) * 100
                    self.after(0, lambda p=pct, i=index, t=total: (self.progress_var.set(p), self.status_var.set(f"Reading metadata: {i} of {t}")))
            self.after(0, lambda: self._scan_done(found))
        except Exception as exc:
            error = str(exc)
            self.after(0, lambda e=error: self._scan_failed(e))

    def _scan_done(self, found: list[AstroFile]) -> None:
        self.items = found
        self.refresh_table()
        self.scan_button.configure(state="normal")
        self._end_operation()
        self.organize_button.configure(state="normal" if any(i.status == "Ready" for i in found) else "disabled")
        self.progress_var.set(100 if found else 0)
        if self.stop_event.is_set():
            self.status_var.set(f"Scan stopped safely after {len(found)} files. Nothing was moved.")
        else:
            self.status_var.set(f"Preview ready: {len(found)} files. Nothing has been moved.")

    def _scan_failed(self, error: str) -> None:
        self.scan_button.configure(state="normal")
        self._end_operation()
        self.status_var.set("Scan failed.")
        messagebox.showerror(APP_NAME, f"Could not finish the scan:\n\n{error}")

    def refresh_table(self) -> None:
        for child in self.tree.get_children():
            self.tree.delete(child)
        query = self.search_var.get().lower().strip()
        selected_type = self.type_var.get()
        for index, item in enumerate(self.items):
            haystack = f"{item.name} {item.target} {item.source} {item.destination}".lower()
            if query and query not in haystack:
                continue
            if selected_type != "All types" and item.frame_type != selected_type:
                continue
            self.tree.insert("", "end", iid=str(index), text=item.name, values=(item.frame_type, item.target, item.date, item.exposure, item.gain, item.filter_name, human_size(item.size), item.review_reason, item.destination))
        self._update_stats()

    def _update_stats(self) -> None:
        calibration = {"Darks", "Flats", "Dark Flats", "Bias"}
        values = {
            "Files": len(self.items),
            "Lights": sum(i.frame_type == "Lights" for i in self.items),
            "Calibration": sum(i.frame_type in calibration for i in self.items),
            "Processed": sum(i.frame_type == "Processed" for i in self.items),
            "Needs Review": sum(i.frame_type == "Needs Review" for i in self.items),
            "Total size": human_size(sum(i.size for i in self.items)),
        }
        for key, value in values.items():
            self.stats_labels[key].configure(text=str(value))

    def show_details(self, _event=None) -> None:
        selection = self.tree.selection()
        if not selection:
            return
        item = self.items[int(selection[0])]
        win = tk.Toplevel(self)
        win.title(f"Metadata — {item.name}")
        win.geometry("720x500")
        frame = ttk.Frame(win, padding=18)
        frame.pack(fill="both", expand=True)
        text = tk.Text(frame, wrap="word", bg="#111827", fg="#e5e7eb", insertbackground="white", relief="flat", font=("Consolas", 10))
        text.pack(fill="both", expand=True)
        for key, value in asdict(item).items():
            text.insert("end", f"{key.replace('_', ' ').title():16} {value}\n")
        text.configure(state="disabled")

    def organize(self) -> None:
        if not self.items:
            return
        operation = "copy" if self.smart_import_active else ("move" if self.mode_var.get().startswith("Move") else "copy")
        count = sum(i.status == "Ready" for i in self.items)
        if count == 0:
            messagebox.showinfo(APP_NAME, "Everything in this scan is already organized.")
            return
        if not messagebox.askyesno(APP_NAME, f"Ready to {operation} {count} files?\n\nEvery destination was shown in the preview. Existing files will never be overwritten."):
            return
        self.scan_button.configure(state="disabled")
        self.organize_button.configure(state="disabled")
        self._begin_operation()
        threading.Thread(target=self._organize_worker, args=(operation,), daemon=True).start()

    def _organize_worker(self, operation: str) -> None:
        output = Path(self.output_var.get())
        log_dir = output / ".astro-organizer"
        log_dir.mkdir(parents=True, exist_ok=True)
        reserved: set[str] = set()
        actions = []
        errors = []
        ready = [i for i in self.items if i.status == "Ready"]
        for index, item in enumerate(ready, 1):
            if self.stop_event.is_set():
                break
            source = Path(item.source)
            destination = unique_destination(Path(item.destination), reserved)
            try:
                destination.parent.mkdir(parents=True, exist_ok=True)
                if operation == "move":
                    shutil.move(str(source), str(destination))
                else:
                    copy_with_stop(source, destination, self.stop_event)
                actions.append({"operation": operation, "source": str(source), "destination": str(destination)})
                item.destination = str(destination)
                item.status = "Moved" if operation == "move" else "Copied"
            except StopRequested:
                item.status = "Stopped before copy completed"
                break
            except Exception as exc:
                item.status = f"Error: {exc}"
                errors.append(f"{source}: {exc}")
            pct = index / max(len(ready), 1) * 100
            self.after(0, lambda p=pct, i=index, t=len(ready): (self.progress_var.set(p), self.status_var.set(f"Organizing: {i} of {t}")))
        payload = {"created": datetime.now().isoformat(timespec="seconds"), "version": APP_VERSION, "actions": actions}
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        log_path = log_dir / f"batch-{stamp}.json"
        with log_path.open("w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)
        self.after(0, lambda: self._organize_done(len(actions), errors, operation))

    def _organize_done(self, count: int, errors: list[str], operation: str) -> None:
        self.scan_button.configure(state="normal")
        self._end_operation()
        self.progress_var.set(100)
        self.refresh_table()
        past = "moved" if operation == "move" else "copied"
        if self.stop_event.is_set():
            self.status_var.set(f"Stopped safely after {count} files were {past}. Completed work is logged and can be undone.")
            messagebox.showinfo(APP_NAME, f"Stopped safely.\n\n{count} completed files were {past}. No partial copy was kept, and Undo Last Batch is available.")
            return
        self.status_var.set(f"Finished: {count} files {past}" + (f", {len(errors)} errors" if errors else "."))
        if errors:
            messagebox.showwarning(APP_NAME, f"Finished with {len(errors)} errors.\n\n" + "\n".join(errors[:8]))
        else:
            messagebox.showinfo(APP_NAME, f"Finished! {count} files were {past} successfully.")

    def _latest_log(self) -> Path | None:
        output = Path(self.output_var.get().strip())
        log_dir = output / ".astro-organizer"
        logs = sorted(log_dir.glob("batch-*.json"), reverse=True) if log_dir.is_dir() else []
        return logs[0] if logs else None

    def undo_last(self) -> None:
        log_path = self._latest_log()
        if not log_path:
            messagebox.showinfo(APP_NAME, "No completed batch was found in this organized library.")
            return
        try:
            payload = json.loads(log_path.read_text(encoding="utf-8"))
            actions = payload.get("actions", [])
        except Exception as exc:
            messagebox.showerror(APP_NAME, f"Could not read the undo log:\n\n{exc}")
            return
        moves = [a for a in actions if a.get("operation") == "move"]
        copies = [a for a in actions if a.get("operation") == "copy"]
        explanation = f"Restore {len(moves)} moved files to their original locations"
        if copies:
            explanation += f" and remove {len(copies)} organized copies"
        if not messagebox.askyesno(APP_NAME, f"Undo the batch from {payload.get('created', 'unknown time')}?\n\n{explanation}.\n\nUndo stops rather than overwriting any file."):
            return
        errors = []
        remaining_actions = []
        undone_destinations: set[str] = set()
        for action in reversed(actions):
            src, dst = Path(action["source"]), Path(action["destination"])
            try:
                if action["operation"] == "move":
                    if src.exists():
                        raise FileExistsError(f"Original location already exists: {src}")
                    src.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(dst), str(src))
                elif action["operation"] == "copy" and dst.exists():
                    if not same_file_version(src, dst):
                        raise OSError(f"Organized copy changed or its source is missing; it was left untouched: {dst}")
                    dst.unlink()
                undone_destinations.add(str(dst).lower())
            except Exception as exc:
                errors.append(str(exc))
                remaining_actions.append(action)
        for item in self.items:
            if item.destination.lower() in undone_destinations:
                item.status = "Undone"
        self.refresh_table()
        if not errors:
            log_path.rename(log_path.with_suffix(".undone.json"))
            messagebox.showinfo(APP_NAME, "The last batch was undone successfully.")
            self.status_var.set("Last batch undone. Exported reports will now show these files as Undone.")
        else:
            # Drop successfully undone actions so a retry never attempts them twice.
            payload["actions"] = list(reversed(remaining_actions))
            try:
                log_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
            except OSError as exc:
                errors.append(f"Could not update the remaining undo log: {exc}")
            messagebox.showwarning(APP_NAME, "Undo stopped on some files:\n\n" + "\n".join(errors[:10]))

    def export_report(self) -> None:
        if not self.items:
            messagebox.showinfo(APP_NAME, "Scan a folder before exporting a report.")
            return
        path = filedialog.asksaveasfilename(title="Export scan report", defaultextension=".csv", filetypes=[("CSV report", "*.csv")])
        if not path:
            return
        with open(path, "w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(asdict(self.items[0]).keys()))
            writer.writeheader()
            writer.writerows(asdict(i) for i in self.items)
        self.status_var.set(f"Report saved: {path}")

    def prepare_stack(self) -> None:
        """Choose a target and imaging nights, then copy them into a safe working project."""
        output = Path(self.output_var.get().strip())
        targets_root = output / "Targets"
        targets = sorted(p.name for p in targets_root.iterdir() if p.is_dir()) if targets_root.is_dir() else []
        if not targets:
            messagebox.showinfo(APP_NAME, "No organized targets were found yet.\n\nOrganize at least one imaging session first.")
            return

        win = tk.Toplevel(self)
        win.title("Prepare Multi-Session Stack")
        win.geometry("680x570")
        win.minsize(600, 500)
        win.transient(self)
        win.grab_set()
        body = ttk.Frame(win, padding=20)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="Prepare Multi-Session Stack", style="Title.TLabel").pack(anchor="w")
        ttk.Label(body, text="Choose one target and the nights you want in a new stacking workspace. Your organized originals are only copied.", style="Muted.TLabel", wraplength=620).pack(anchor="w", pady=(4, 18))

        ttk.Label(body, text="Target").pack(anchor="w")
        target_var = tk.StringVar(value=targets[0])
        target_combo = ttk.Combobox(body, textvariable=target_var, values=targets, state="readonly")
        target_combo.pack(fill="x", pady=(4, 14))
        ttk.Label(body, text="Imaging sessions").pack(anchor="w")
        sessions = tk.Listbox(body, selectmode="extended", exportselection=False, height=11,
                              bg="#111827", fg="#e5e7eb", selectbackground="#1d4ed8",
                              relief="flat", highlightthickness=1, highlightbackground="#344257",
                              font=("Segoe UI", 10))
        sessions.pack(fill="both", expand=True, pady=(4, 14))

        project_var = tk.StringVar(value=str(output / "Stacking Projects"))
        row = ttk.Frame(body)
        row.pack(fill="x")
        ttk.Label(row, text="Project location").pack(anchor="w")
        entry_row = ttk.Frame(body)
        entry_row.pack(fill="x", pady=(4, 15))
        ttk.Entry(entry_row, textvariable=project_var).pack(side="left", fill="x", expand=True)
        def browse_project():
            choice = filedialog.askdirectory(title="Choose the stacking-project folder", parent=win, mustexist=False)
            if choice:
                project_var.set(choice)
        ttk.Button(entry_row, text="Browse…", command=browse_project).pack(side="left", padx=(8, 0))

        def load_sessions(_event=None):
            sessions.delete(0, "end")
            target_path = targets_root / target_var.get()
            dates = sorted((p.name for p in target_path.iterdir() if p.is_dir() and (p / "Lights").is_dir()), reverse=True)
            for date in dates:
                count = sum(1 for p in (target_path / date / "Lights").iterdir() if p.is_file() and p.suffix.lower() in RAW_EXTENSIONS)
                sessions.insert("end", f"{date}    ({count} light frames)")
            if dates:
                sessions.selection_set(0, "end")
        target_combo.bind("<<ComboboxSelected>>", load_sessions)
        load_sessions()

        buttons = ttk.Frame(body)
        buttons.pack(fill="x")
        ttk.Button(buttons, text="Cancel", command=win.destroy).pack(side="right")
        def begin():
            chosen = [sessions.get(i).split()[0] for i in sessions.curselection()]
            project_root = Path(project_var.get().strip())
            if not chosen:
                messagebox.showerror(APP_NAME, "Select at least one imaging session.", parent=win)
                return
            if not str(project_root):
                messagebox.showerror(APP_NAME, "Choose a project location.", parent=win)
                return
            target = target_var.get()
            win.destroy()
            self._begin_operation()
            threading.Thread(target=self._prepare_stack_worker, args=(targets_root, target, chosen, project_root), daemon=True).start()
        ttk.Button(buttons, text="Create Stacking Project", style="Accent.TButton", command=begin).pack(side="right", padx=8)

    def _prepare_stack_worker(self, targets_root: Path, target: str, dates: list[str], project_root: Path) -> None:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        project = project_root / safe_component(target, "Unknown Target") / f"Multi-Session {stamp}"
        manifest_rows = []
        errors = []
        files: list[tuple[str, Path]] = []
        for date in dates:
            light_dir = targets_root / target / date / "Lights"
            files.extend((date, p) for p in light_dir.iterdir() if p.is_file() and p.suffix.lower() in RAW_EXTENSIONS)
        total = len(files)
        for index, (date, source) in enumerate(files, 1):
            if self.stop_event.is_set():
                break
            destination = project / "Sessions" / date / "Lights" / source.name
            try:
                destination.parent.mkdir(parents=True, exist_ok=True)
                if destination.exists():
                    if destination.stat().st_size == source.stat().st_size:
                        status = "Already present"
                    else:
                        destination = unique_destination(destination, set())
                        copy_with_stop(source, destination, self.stop_event)
                        status = "Copied with renamed collision"
                else:
                    copy_with_stop(source, destination, self.stop_event)
                    status = "Copied"
                manifest_rows.append({"session": date, "source": str(source), "project_file": str(destination), "status": status})
            except StopRequested:
                break
            except Exception as exc:
                errors.append(f"{source}: {exc}")
            pct = index / max(total, 1) * 100
            self.after(0, lambda p=pct, i=index, t=total: (self.progress_var.set(p), self.status_var.set(f"Preparing multi-session project: {i} of {t}")))
        project.mkdir(parents=True, exist_ok=True)
        manifest = project / "session_manifest.csv"
        with manifest.open("w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.DictWriter(handle, fieldnames=["session", "source", "project_file", "status"])
            writer.writeheader()
            writer.writerows(manifest_rows)
        guide = project / "README - STACKING.txt"
        guide.write_text(
            f"{target} — Multi-Session Stacking Project\n"
            f"Created: {datetime.now().isoformat(timespec='seconds')}\n"
            f"Sessions: {', '.join(dates)}\n"
            f"Light frames: {len(manifest_rows)}\n\n"
            "Your organized originals were not changed. Each night is kept in its own Sessions\\DATE\\Lights folder.\n"
            "Calibrate each night's raw lights with the matching flats/darks, then register and combine the calibrated results across nights.\n"
            "The CSV manifest records where every copied frame came from.\n",
            encoding="utf-8"
        )
        self.after(0, lambda: self._prepare_stack_done(project, len(manifest_rows), errors))

    def _prepare_stack_done(self, project: Path, count: int, errors: list[str]) -> None:
        self._end_operation()
        self.progress_var.set(100)
        if self.stop_event.is_set():
            self.status_var.set(f"Stacking-project copy stopped safely after {count} complete files.")
            messagebox.showinfo(APP_NAME, f"Stopped safely after {count} complete files. No partial file was kept.\n\nPartial project location:\n{project}")
            return
        self.status_var.set(f"Multi-session project ready: {count} light frames from organized sessions.")
        if errors:
            messagebox.showwarning(APP_NAME, f"Project created with {len(errors)} copy errors.\n\nLocation:\n{project}\n\n" + "\n".join(errors[:8]))
        else:
            messagebox.showinfo(APP_NAME, f"Multi-session stacking project created!\n\n{count} light frames were copied. Your organized originals were not changed.\n\nLocation:\n{project}")

    def cleanup_analyzer(self) -> None:
        initial = self.output_var.get().strip() or self.source_var.get().strip()
        folder = filedialog.askdirectory(title="Choose a folder to analyze for cleanup", initialdir=initial if Path(initial).is_dir() else None)
        if not folder:
            return
        self.cleanup_button.configure(state="disabled")
        self._begin_operation()
        self.status_var.set("Analyzing cleanup candidates and hashing possible duplicates…")
        self.progress_var.set(0)
        threading.Thread(target=self._cleanup_scan_worker, args=(Path(folder),), daemon=True).start()

    def _cleanup_scan_worker(self, root: Path) -> None:
        try:
            candidates, empty_dirs = analyze_cleanup(root, self.stop_event)
            self.after(0, lambda: self._show_cleanup_results(root, candidates, empty_dirs))
        except StopRequested:
            self.after(0, self._cleanup_stopped)
        except Exception as exc:
            error = str(exc)
            self.after(0, lambda e=error: (self.cleanup_button.configure(state="normal"), self._end_operation(), messagebox.showerror(APP_NAME, f"Cleanup analysis failed:\n\n{e}")))

    def _cleanup_stopped(self) -> None:
        self.cleanup_button.configure(state="normal")
        self._end_operation()
        self.status_var.set("Cleanup analysis stopped. Nothing was changed.")

    def _show_cleanup_results(self, root: Path, candidates: list[CleanupCandidate], empty_dirs: list[Path]) -> None:
        self.cleanup_button.configure(state="normal")
        self._end_operation()
        self.progress_var.set(100)
        total = sum(c.size for c in candidates)
        self.status_var.set(f"Cleanup analysis found {len(candidates)} candidates totaling {human_size(total)}. Nothing was changed.")
        win = tk.Toplevel(self)
        win.title("Cleanup Analyzer — Review Required")
        win.geometry("1120x680")
        win.minsize(850, 520)
        body = ttk.Frame(win, padding=18)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="Cleanup Analyzer", style="Title.TLabel").pack(anchor="w")
        ttk.Label(body, text=f"{len(candidates)} candidates • {human_size(total)} possible savings • {len(empty_dirs)} empty folders. Nothing is selected automatically.", style="Muted.TLabel").pack(anchor="w", pady=(3, 12))
        columns = ("category", "confidence", "size", "reason")
        tree = ttk.Treeview(body, columns=columns, show="tree headings", selectmode="extended")
        tree.heading("#0", text="File")
        for key, title in (("category", "Category"), ("confidence", "Confidence"), ("size", "Size"), ("reason", "Why it was flagged")):
            tree.heading(key, text=title)
        tree.column("#0", width=330)
        tree.column("category", width=165)
        tree.column("confidence", width=85, anchor="center")
        tree.column("size", width=90, anchor="e")
        tree.column("reason", width=420)
        tree.pack(fill="both", expand=True)
        for index, candidate in enumerate(candidates):
            tree.insert("", "end", iid=str(index), text=str(Path(candidate.path).relative_to(root)), values=(candidate.category, candidate.confidence, human_size(candidate.size), candidate.reason))
        ttk.Label(body, text="Select only files you have reviewed. Selected files will be moved to Cleanup Quarantine, not deleted.", style="Muted.TLabel").pack(anchor="w", pady=(10, 5))
        buttons = ttk.Frame(body)
        buttons.pack(fill="x")
        ttk.Button(buttons, text="Close", command=win.destroy).pack(side="right")

        exact_duplicates = [candidate for candidate in candidates if candidate.category == "Exact duplicate"]

        def delete_exact_duplicates() -> None:
            amount = sum(candidate.size for candidate in exact_duplicates)
            if not exact_duplicates:
                messagebox.showinfo(APP_NAME, "No exact duplicates were found.", parent=win)
                return
            if not messagebox.askyesno(
                APP_NAME,
                f"Delete {len(exact_duplicates)} exact duplicate files and recover {human_size(amount)}?\n\n"
                "Every file is a SHA-256-confirmed extra copy, and one matching copy will be preserved. "
                "Deleted duplicates will be moved to Astro Trash, not permanently erased.",
                parent=win,
            ):
                return
            trash, actions, errors = trash_exact_duplicates(root, exact_duplicates)
            win.destroy()
            self.status_var.set(f"Deleted {len(actions)} exact duplicates to Astro Trash. One verified copy of each remains.")
            if errors:
                messagebox.showwarning(APP_NAME, f"Moved {len(actions)} duplicates to Astro Trash with {len(errors)} errors.\n\n" + "\n".join(errors[:8]))
            else:
                messagebox.showinfo(APP_NAME, f"{len(actions)} exact duplicates were moved to Astro Trash.\n\nOne verified copy of each file remains.\n\nLocation:\n{trash}")

        def quarantine_selected() -> None:
            chosen = [candidates[int(i)] for i in tree.selection()]
            if not chosen:
                messagebox.showinfo(APP_NAME, "Select one or more reviewed files first.", parent=win)
                return
            amount = sum(c.size for c in chosen)
            if not messagebox.askyesno(APP_NAME, f"Move {len(chosen)} selected files ({human_size(amount)}) into quarantine?\n\nThey will not be permanently deleted.", parent=win):
                return
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
            quarantine = root / "Cleanup Quarantine" / stamp
            actions, errors = [], []
            reserved: set[str] = set()
            for candidate in chosen:
                source = Path(candidate.path)
                try:
                    destination = unique_destination(quarantine / source.relative_to(root), reserved)
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(source), str(destination))
                    actions.append({"source": str(source), "destination": str(destination), "category": candidate.category})
                except Exception as exc:
                    errors.append(f"{source}: {exc}")
            quarantine.mkdir(parents=True, exist_ok=True)
            (quarantine / "cleanup_manifest.json").write_text(json.dumps({"created": datetime.now().isoformat(timespec="seconds"), "version": APP_VERSION, "actions": actions}, indent=2), encoding="utf-8")
            win.destroy()
            self.status_var.set(f"Quarantined {len(actions)} files. No files were permanently deleted.")
            if errors:
                messagebox.showwarning(APP_NAME, f"Quarantined {len(actions)} files with {len(errors)} errors.\n\n" + "\n".join(errors[:8]))
            else:
                messagebox.showinfo(APP_NAME, f"{len(actions)} files were moved into quarantine.\n\nLocation:\n{quarantine}")

        ttk.Button(buttons, text="Quarantine Selected", style="Accent.TButton", command=quarantine_selected).pack(side="right", padx=8)
        duplicate_button = ttk.Button(buttons, text=f"Delete Exact Duplicates ({len(exact_duplicates)})", style="Danger.TButton", command=delete_exact_duplicates)
        duplicate_button.pack(side="left")
        if not exact_duplicates:
            duplicate_button.configure(state="disabled")


if __name__ == "__main__":
    OrganizerApp().mainloop()
