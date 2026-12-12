"""Writes a one-page demo invoice PDF to docs/demo/<number>.pdf (no PDF library needed).

Usage: .venv/Scripts/python scripts/make_demo_invoice.py INV-2026-004 "Corrugated boxes (PO 7815)" 4,250.00 2026-12-06 2027-02-04

Each document has a different description, so its hash, and the registry's document key, differ too. A
repaid invoice keeps its number and document key for good, so each demonstration needs a new invoice.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def pdf(lines: list[str]) -> bytes:
    def esc(s: str) -> str:
        return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    text = ["BT", "/F1 12 Tf", "14 TL", "72 760 Td"] + [f"({esc(line)}) Tj T*" for line in lines] + ["ET"]
    stream = "\n".join(text).encode("latin-1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for i, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


def main() -> None:
    number, description, amount, issued, due = sys.argv[1:6]
    lines = [
        "TAX INVOICE",
        f"Invoice number: {number}    Issue date: {issued}    Due date: {due}",
        "From: Acme Components Pte Ltd (UEN 201912345A)    To: Global Retail Pte Ltd (UEN 198700001K)",
        f"Description: {description}    Amount due: SGD {amount}",
        "Demo document for the SC6106 InvoiceChain project. Not a real invoice.",
    ]
    path = ROOT / "docs" / "demo" / f"{number}.pdf"
    path.write_bytes(pdf(lines))
    print(f"wrote {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
