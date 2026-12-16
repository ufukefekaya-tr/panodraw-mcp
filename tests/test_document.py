import ezdxf
from pypdf import PdfReader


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
