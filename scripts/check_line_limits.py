"""Verifica que ningún archivo fuente supere el máximo de líneas permitido."""

from __future__ import annotations

import argparse
from pathlib import Path

DEFAULT_MAX_LINES = 500
SOURCE_DIRS = ("src", "web", "scripts")
SOURCE_EXTENSIONS = {".py", ".html", ".css", ".js"}


def find_oversized_files(root: Path, max_lines: int) -> list[tuple[Path, int]]:
    """Devuelve la lista de archivos que superan `max_lines` líneas."""
    violations: list[tuple[Path, int]] = []
    for folder_name in SOURCE_DIRS:
        folder = root / folder_name
        if not folder.exists():
            continue
        for path in sorted(folder.rglob("*")):
            if not path.is_file() or path.suffix not in SOURCE_EXTENSIONS:
                continue
            line_count = len(path.read_text(encoding="utf-8").splitlines())
            if line_count > max_lines:
                violations.append((path.relative_to(root), line_count))
    return violations


def parse_args() -> argparse.Namespace:
    """Procesa argumentos de línea de comandos."""
    parser = argparse.ArgumentParser(description="Verifica límite máximo de líneas por archivo")
    parser.add_argument("--max-lines", type=int, default=DEFAULT_MAX_LINES)
    return parser.parse_args()


def main() -> None:
    """Punto de entrada CLI."""
    args = parse_args()
    root = Path(__file__).resolve().parent.parent
    violations = find_oversized_files(root, args.max_lines)
    if violations:
        for rel_path, count in violations:
            print(f"ERROR: {rel_path} tiene {count} líneas (máximo: {args.max_lines})")
        raise SystemExit(1)
    print(f"OK: todos los archivos fuente tienen <= {args.max_lines} líneas.")


if __name__ == "__main__":
    main()
