"""Journal backup, verification, restore and export. Close the app before restoring.

    python -m standalone_mvp3.backup create
    python -m standalone_mvp3.backup verify  <backup.sqlite3>
    python -m standalone_mvp3.backup restore <backup.sqlite3>
"""
import argparse
from pathlib import Path

from src import journal_transfer
from src.session_storage import RecordingError, SessionStorage

from .server import private_directory


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("create", "verify", "restore"))
    parser.add_argument("file", nargs="?", type=Path)
    parser.add_argument("--data-dir", type=Path, default=Path.home() / ".trade-alerts" / "mvp3")
    args = parser.parse_args(argv)
    if args.command != "create" and args.file is None:
        parser.error(args.command + " needs a backup file")
    try:
        directory = private_directory(args.data_dir)
        if args.command == "create":
            with SessionStorage(directory) as storage:
                result = journal_transfer.backup(storage)
            print("PASS: backup written to", result["path"])
        elif args.command == "verify":
            result = journal_transfer.verify(args.file)
            print("PASS: backup is intact")
        else:
            result = journal_transfer.restore(args.file, directory)
            print("PASS: journal restored")
            if result["previous"]:
                print("Previous journal saved to", result["previous"])
        print("trades: %d, history records: %d" % (result["trades"], result["records"]))
        return 0
    except RecordingError as exc:
        print("FAIL: the journal is open in another process; close it first.", exc)
    except (ValueError, OSError) as exc:
        print("FAIL:", exc)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
