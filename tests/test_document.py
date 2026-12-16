import ezdxf
from pypdf import PdfReader


def test_title_block_and_font_distinguish_the_two_profiles(active):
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
    simple = PdfReader(path / "SIMPLE/drawing.pdf").pages[0]
    technical_faces = [
        entry.get_object()["/BaseFont"]
        for entry in technical["/Resources"]["/Font"].values()
    ]
    assert any("DINish" in name for name in technical_faces)
    assert {"PROJE", "BELGE NO", "PAFTA KODU", "PAFTA ADI", "REVİZYON", "ÖLÇEK"} <= set(
        technical.extract_text().splitlines()
    )
    simple_labels = simple.extract_text().splitlines()
    assert "MAKİNE / İŞLEV" in simple_labels
    assert "MAKİNE / İŞLEV" not in technical.extract_text().splitlines()
    assert "fonts/DINish-Regular.ttf" in built["artifacts"]
    frame_lines = {}
    for view, expected_font in (("TECHNICAL", "PD_TECHNICAL"), ("SIMPLE", "PD_SIMPLE")):
        dxf = ezdxf.readfile(path / view / "sheet-0001.dxf")
        assert expected_font in {
            entity.dxf.style for entity in dxf.modelspace().query("TEXT")
        }
        frame_lines[view] = len(dxf.modelspace().query('LINE[layer=="PD_FRAME"]'))
    assert frame_lines["TECHNICAL"] > frame_lines["SIMPLE"] > 4
