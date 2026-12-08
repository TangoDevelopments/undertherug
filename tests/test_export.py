"""The results page's Excel export (`static/app.js`, written in the browser): run the same writer under Node and
check the file is a well-formed .xlsx. Skipped where Node isn't installed."""
import json
import shutil
import subprocess
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

JS = Path(__file__).resolve().parent.parent / "undertherug" / "static" / "app.js"
NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_excel_export_is_a_valid_workbook(tmp_path):
    src = JS.read_text()
    writer = src[src.index("// a minimal .xlsx writer"):src.index("function download(")]
    sheets = [{"name": "Side wallets", "widths": [6, 48], "freeze": 2,
               "rows": [[{"v": "Cooker: wallets strongly linked on-chain", "bold": True}],
                        [{"v": "Rank", "bold": True}, {"v": "Address", "bold": True}, {"v": "Solscan", "bold": True}],
                        [1, "8deJ9xeUvXSJwicYptA9mHsU2rN2pDx37KWzkDkEXhU6", {"link": "https://solscan.io/account/x?a=1&b=2", "text": "Open"}],
                        [2.5, 'quotes " & <tags> é ✓', None]]},
              {"name": "Other: KOLs/linked?", "rows": [["x"]]}]
    out = tmp_path / "t.xlsx"
    script = (writer + f"\nconst b = xlsx({json.dumps(sheets)});\n"
              f"b.arrayBuffer().then((a) => require('fs').writeFileSync({json.dumps(str(out))}, Buffer.from(a)));\n")
    (tmp_path / "w.js").write_text(script)
    subprocess.run(["node", str(tmp_path / "w.js")], check=True, timeout=30)
    with zipfile.ZipFile(out) as z:
        assert z.testzip() is None
        names = set(z.namelist())
        assert {"[Content_Types].xml", "_rels/.rels", "xl/workbook.xml", "xl/styles.xml",
                "xl/worksheets/sheet1.xml", "xl/worksheets/sheet2.xml"} <= names
        for n in names:
            ET.fromstring(z.read(n))                       # every part is well-formed XML
        wb = ET.fromstring(z.read("xl/workbook.xml"))
        assert [s.get("name") for s in wb.iter(f"{{{NS['m']}}}sheet")] == ["Side wallets", "Other  KOLs linked "]
        sh = ET.fromstring(z.read("xl/worksheets/sheet1.xml"))
        cells = {c.get("r"): c for c in sh.iter(f"{{{NS['m']}}}c")}
        assert cells["A3"].find("m:v", NS).text == "1" and cells["A4"].find("m:v", NS).text == "2.5"
        assert cells["B3"].find("m:is/m:t", NS).text == "8deJ9xeUvXSJwicYptA9mHsU2rN2pDx37KWzkDkEXhU6"
        assert cells["B4"].find("m:is/m:t", NS).text == 'quotes " & <tags> é ✓'
        assert cells["C3"].find("m:f", NS).text == 'HYPERLINK("https://solscan.io/account/x?a=1&b=2","Open")'
        assert cells["A1"].get("s") == "1" and "C4" not in cells
