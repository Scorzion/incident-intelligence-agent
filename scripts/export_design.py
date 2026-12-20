"""Export the design Markdown with pdfLaTeX, including a four-page limit."""

import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
ESCAPE = str.maketrans({
    "\\": r"\textbackslash{}", "{": r"\{", "}": r"\}", "#": r"\#", "$": r"\$",
    "%": r"\%", "&": r"\&", "_": r"\_", "^": r"\textasciicircum{}", "~": r"\textasciitilde{}",
})
HEADER = r"""
\documentclass[10pt,a4paper]{article}
\usepackage[margin=22mm]{geometry}
\usepackage{parskip}
\usepackage{xcolor}
\usepackage{hyperref}
\input{glyphtounicode}
\pdfgentounicode=1
\definecolor{heading}{RGB}{16,51,82}
\hypersetup{pdftitle={Incident Intelligence Agent},pdfauthor={IITM FedEx SMART Center Hackathon team}}
\setlength{\parskip}{6pt}
\begin{document}
"""


def main() -> None:
    """Render the design from its Markdown source and check its length."""
    source = (ROOT / "docs/design.md").read_text(encoding="utf-8")
    text = [HEADER]
    for paragraph in source.split("\n\n"):
        if paragraph.startswith("# "):
            text.append(r"{\color{heading}\LARGE\bfseries " + paragraph[2:].strip().translate(ESCAPE) + "}")
        elif paragraph.startswith("## "):
            text.append(r"\section*{\color{heading} " + paragraph[3:].strip().translate(ESCAPE) + "}")
        else:
            text.append(paragraph.strip().translate(ESCAPE))
    text.append(r"\end{document}")
    with TemporaryDirectory(prefix="incident-design-") as name:
        folder = Path(name)
        (folder / "design.tex").write_text("\n\n".join(text), encoding="utf-8")
        environment = {**os.environ, "TEXMFVAR": str(folder / "texmf-var"),
                       "TEXMFCONFIG": str(folder / "texmf-config")}
        result = subprocess.run(["pdflatex", "-halt-on-error", "-interaction=nonstopmode", "design.tex"],
                                cwd=folder, env=environment, capture_output=True, text=True, check=False)
        if result.returncode:
            raise RuntimeError(result.stdout[-4000:] + result.stderr[-4000:])
        info = subprocess.check_output(["pdfinfo", str(folder / "design.pdf")], text=True)
        pages = re.search(r"^Pages:\s+(\d+)$", info, re.MULTILINE)
        if pages is None or int(pages[1]) > 4:
            raise ValueError("Design PDF exceeds the four-page requirement")
        shutil.copyfile(folder / "design.pdf", ROOT / "docs/design.pdf")


if __name__ == "__main__":
    main()
