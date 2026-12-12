import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import tickdoctor as td

def test_property_update_preserves_unrelated_comments(tmp_path,monkeypatch):
    f=tmp_path/"server.properties"
    f.write_text("# keep me\nview-distance=12\nmotd=hello\n")
    td.set_property(f,"view-distance",8)
    text=f.read_text()
    assert "# keep me" in text and "motd=hello" in text and "view-distance=8" in text

def test_yaml_nested_set_round_trip(tmp_path,monkeypatch):
    f=tmp_path/"paper.yml"
    f.write_text("# preserved\nchunks:\n  max-auto-save-chunks-per-tick: 12\n")
    monkeypatch.setattr(td,"paths",lambda:{"base":tmp_path,"server.properties":tmp_path/"server.properties","spigot.yml":tmp_path/"spigot.yml","config/paper-world-defaults.yml":f})
    td.set_value("config/paper-world-defaults.yml","chunks.max-auto-save-chunks-per-tick",8)
    text=f.read_text()
    assert "# preserved" in text and "max-auto-save-chunks-per-tick: 8" in text

def test_ai_allowlist_ranges():
    assert ("server.properties","view-distance") in td.SAFE
    low,high,_=td.SAFE[("server.properties","view-distance")]
    assert (low,high)==(3,12)
