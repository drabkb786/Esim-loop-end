import hashlib
import json
import os
import re
import tempfile
import time
import tomllib
from dataclasses import asdict, replace
from pathlib import Path

from .config import ConfigError, load


def render(data):
    lines = [f"revision = {data.get('revision', 1)}"]
    for section in ("limits", "recovery", "routes", "listeners"):
        if section not in data:
            continue
        many = section in ("routes", "listeners")
        for table in data[section] if many else [data[section]]:
            lines.extend(["", f"[[{section}]]" if many else f"[{section}]"])
            for key, value in table.items():
                encoded = json.dumps(value, ensure_ascii=False, allow_nan=False)
                lines.append(f"{key} = {encoded}")
    return "\n".join(lines) + "\n"


def atomic(path, text):
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".revision-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def tunables(settings):
    return {key: asdict(getattr(settings, key)) for key in ("limits", "recovery")}


class Revisions:
    def __init__(self, path):
        self.path = Path(path).resolve(strict=True)
        self.folder = self.path.with_name(self.path.name + ".backups")
        self.text = self.path.read_text(encoding="utf-8")
        self.settings = load(self.path, document=self.text)

    def verify(self):
        if self.path.read_text(encoding="utf-8") != self.text:
            raise ConfigError("configuration changed outside the panel")
        if self.folder.is_symlink():
            raise ConfigError("unsafe backup directory")

    def backups(self):
        self.verify()
        if not self.folder.is_dir():
            return []
        if os.name != "nt" and self.folder.stat().st_mode & 0o077:
            raise ConfigError("unsafe backup permissions")
        return sorted((p.stem for p in self.folder.glob("*.toml")
                       if re.fullmatch(r"[0-9]{16,21}", p.stem)
                       and p.is_file() and not p.is_symlink()), reverse=True)

    def save(self):
        self.verify()
        self.folder.mkdir(mode=0o700, exist_ok=True)
        previous = self.backups()
        key = str(time.time_ns())
        atomic(self.folder / (key + ".toml"), render(tomllib.loads(self.text)))
        for old in previous[19:]:
            (self.folder / (old + ".toml")).unlink(missing_ok=True)
        return key

    def candidate(self, changes, restore=None, *, offline=False):
        self.verify()
        data = tomllib.loads(self.text)
        if restore is not None:
            if restore not in self.backups() or changes:
                raise ConfigError("invalid backup")
            backup = (self.folder / (restore + ".toml")).read_text(encoding="utf-8")
            load(self.path, document=backup)
            old = tomllib.loads(backup)
            if not offline and any(old.get(k, []) != data.get(k, []) for k in ("routes", "listeners")):
                raise ConfigError("topology changes require offline restore")
            data = old
        else:
            baseline = tunables(self.settings)
            if type(changes) is not dict or not changes or changes.keys() - baseline.keys():
                raise ConfigError("invalid section")
            for section, values in changes.items():
                if type(values) is not dict or values.keys() - baseline[section].keys():
                    raise ConfigError("invalid option")
                if any(type(x) not in (int, float) for x in values.values()):
                    raise ConfigError("expected number")
                data.setdefault(section, {}).update(values)
        data["revision"] = self.settings.revision + 1
        text = render(data)
        parsed = load(self.path, document=text)
        new = parsed if offline else replace(self.settings, revision=parsed.revision,
                                            limits=parsed.limits, recovery=parsed.recovery)
        digest = hashlib.sha256(text.encode()).hexdigest()
        return new, text, digest

    def apply(self, candidate, expected):
        new, text, digest = candidate
        if expected != digest or new.revision != self.settings.revision + 1:
            raise ConfigError("stale preview")
        self.save()
        self.verify()
        atomic(self.path, text)
        self.settings, self.text = new, text
        return new
