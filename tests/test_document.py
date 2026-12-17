import ezdxf
from pypdf import PdfReader


def test_dxf_encoding_is_identical_across_process_seeds(tmp_path):
    import os
    import subprocess
    import sys

    code = """
import sys
from pathlib import Path
from panodraw_mcp.scene import Page
from panodraw_mcp.output import make_dxf
make_dxf(Path(sys.argv[1]), Page(1,"motor_power","Test",420,297))
"""
    outputs = []
    for seed in range(1, 6):
        path = tmp_path / f"sheet-{seed}.dxf"
        subprocess.run(
            [sys.executable, "-B", "-c", code, str(path)],
            check=True,
            env={**os.environ, "PYTHONHASHSEED": str(seed)},
        )
        outputs.append(path.read_bytes())
    assert len(set(outputs)) == 1
    assert outputs[0].replace(b"\r\n", b"").find(b"\n") == -1


def test_title_block_and_font_in_technical_only_package(active):
    service, cli, project = active
    built = cli(
        "drawing",
        project_id=project["id"],
        operation="build",
        build_id="document",
        expected_sha256=project["model_sha256"],
    )
    path = service.workspace.build_path(project["id"], built["build_id"])
    technical = PdfReader(path / "TECHNICAL/drawing.pdf").pages[0]
    assert not (path / "SIMPLE").exists()
    technical_faces = [
        entry.get_object()["/BaseFont"]
        for entry in technical["/Resources"]["/Font"].values()
    ]
    assert any("DINish" in name for name in technical_faces)
    assert {"PROJE", "BELGE NO", "PAFTA KODU", "PAFTA ADI", "REVİZYON", "ÖLÇEK"} <= set(
        technical.extract_text().splitlines()
    )
    assert "fonts/DINish-Regular.ttf" in built["artifacts"]
    dxf = ezdxf.readfile(path / "TECHNICAL/sheet-0001.dxf")
    assert "PD_TECHNICAL" in {
        entity.dxf.style for entity in dxf.modelspace().query("TEXT")
    }
    assert "PD_SIMPLE" not in dxf.styles
    assert len(dxf.modelspace().query('LINE[layer=="PD_FRAME"]')) > 4
