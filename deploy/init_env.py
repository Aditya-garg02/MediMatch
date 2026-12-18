"""Create a local .env from the committed sample without overwriting existing settings."""

import argparse
import base64
import os
from pathlib import Path
import secrets


ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--production", action="store_true", help="Generate the hosted template in synthetic-only mode.")
    args = parser.parse_args()
    target = args.output or ROOT / (".env.production" if args.production else ".env")
    replacements = {
        "POSTGRES_PASSWORD": secrets.token_urlsafe(32),
        "MM_SIGNING_KEY": secrets.token_urlsafe(48),
        "MM_ENCRYPTION_KEY": base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii"),
    }
    template = (ROOT / ".env.example").read_text(encoding="utf-8")
    if args.production:
        template = (template.replace("MM_ORIGIN=http://localhost:3000", "MM_ORIGIN=https://medimatch.example.com")
                    .replace("MM_SYNTHETIC_ONLY=false", "MM_SYNTHETIC_ONLY=true")
                    .replace("MM_SMTP_PORT=\n", "MM_SMTP_PORT=587\n")
                    .replace("MM_SMTP_STARTTLS=\n", "MM_SMTP_STARTTLS=true\n"))
    content = "\n".join(
        f"{line[:-1]}={replacements[line[:-1]]}" if line.endswith("=") and line[:-1] in replacements else line
        for line in template.splitlines()
    ) + "\n"
    try:
        descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as output:
            output.write(content)
    except FileExistsError:
        print(f"Using existing environment file: {target}")
        return 0
    print(f"Created environment file: {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
