"""Servizio in background: systemctl/launchctl/schtasks, rete e browser simulati (nessun effetto reale)."""
import pytest

from app import service as sv


class Env:
    def __init__(self):
        self.calls, self.up, self.opened, self.rc = [], False, [], {}
        self.systemd = True

    def run(self, argv, timeout=20):
        self.calls.append(list(argv))
        key = " ".join(argv[:3])
        if argv[:2] == ["systemctl", "--user"] and argv[2] == "show-environment":
            return (0 if self.systemd else 1), ""
        if argv[:3] == ["systemctl", "--user", "start"]:
            self.up = True
        if argv[:3] == ["systemctl", "--user", "stop"]:
            self.up = False
        if argv[:3] == ["systemctl", "--user", "is-enabled"]:
            return 0, "enabled\n"
        if len(argv) >= 3 and argv[-2:] == ["service", "run"]:   # avvio staccato simulato
            self.up = True
        return self.rc.get(key, 0), ""

    def health(self, port):
        return {"app": "atlas", "api": "v1", "version": "3.0.6"} if self.up and port == 8100 else None


@pytest.fixture()
def env(monkeypatch, tmp_path):
    e = Env()
    monkeypatch.setattr(sv, "_RUN", e.run)
    monkeypatch.setattr(sv, "_HEALTH", e.health)
    monkeypatch.setattr(sv, "_OPEN", e.opened.append)
    monkeypatch.setattr(sv, "_SLEEP", lambda s: None)
    monkeypatch.setattr(sv, "_platform", lambda: "linux")
    monkeypatch.setattr(sv, "SYSTEM_UNIT", tmp_path / "none.service")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("ATLAS_DESKTOP_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("ATLAS_SERVICE_PORT", raising=False)
    monkeypatch.setattr(sv, "exe_command", lambda: ["/usr/bin/atlas-backend"])
    return e


def test_data_dir_matches_desktop_app_dir(monkeypatch, tmp_path):
    monkeypatch.delenv("ATLAS_DESKTOP_DATA_DIR", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    assert sv.data_dir() == tmp_path / ".local/share/com.fredrichlabs.atlas"
    monkeypatch.setattr(sv, "_platform", lambda: "macos")
    assert str(sv.data_dir()).endswith("Library/Application Support/com.fredrichlabs.atlas")
    monkeypatch.setattr(sv, "_platform", lambda: "windows")
    monkeypatch.setenv("APPDATA", str(tmp_path / "AppData"))
    assert sv.data_dir() == tmp_path / "AppData" / "com.fredrichlabs.atlas"


def test_unit_text_runs_service_run_with_port_and_restart():
    t = sv.unit_text(["/usr/bin/atlas-backend"])
    assert "ExecStart=/usr/bin/atlas-backend service run" in t and "ATLAS_PORT=8100" in t
    assert "Restart=on-failure" in t and "WantedBy=default.target" in t and "%h/.local/share/com.fredrichlabs.atlas" in t


def test_status_down_then_up(env):
    out = sv.cmd_status()
    assert out.startswith("fermo") and "Avvio al login: si'" in out
    env.up = True
    out = sv.cmd_status()
    assert "attivo (versione 3.0.6)" in out and "http://127.0.0.1:8100/" in out


def test_start_via_systemd_writes_user_unit_and_waits(env, tmp_path):
    out = sv.cmd_start()
    assert out == "attivo: http://127.0.0.1:8100/"
    assert ["systemctl", "--user", "start", "instinctt"] in env.calls
    unit = tmp_path / "cfg/systemd/user/instinctt.service"
    assert unit.is_file() and "service run" in unit.read_text()
    assert sv.cmd_start().startswith("gia' attivo")          # idempotente


def test_start_prefers_packaged_system_unit(env, tmp_path, monkeypatch):
    sysu = tmp_path / "sys.service"
    sysu.write_text("[Service]\n")
    monkeypatch.setattr(sv, "SYSTEM_UNIT", sysu)
    sv.cmd_start()
    assert not (tmp_path / "cfg/systemd/user/instinctt.service").exists()


def test_start_without_systemd_falls_back_to_detached_process(env):
    env.systemd = False
    out = sv.cmd_start()
    assert out.startswith("attivo:") and ["/usr/bin/atlas-backend", "service", "run"] in env.calls
    assert not any(c[:3] == ["systemctl", "--user", "start"] for c in env.calls)


def test_start_reports_timeout_without_hanging(env, monkeypatch):
    monkeypatch.setattr(sv, "wait_up", lambda timeout=30.0: None)
    env.rc["systemctl --user start"] = 0
    assert "non risponde" in sv.cmd_start()
    env.up = False
    env.rc["systemctl --user start"] = 1
    assert sv.cmd_start().startswith("errore")


def test_stop_uses_systemd_when_unit_installed(env, tmp_path):
    sv.cmd_start()
    assert sv.cmd_stop() == "fermato" and ["systemctl", "--user", "stop", "instinctt"] in env.calls
    assert sv.cmd_stop() == "non era attivo"


def test_stop_without_unit_sends_authenticated_quit(env, monkeypatch):
    env.systemd = False
    sv.cmd_start()
    sent = []
    monkeypatch.setattr(sv, "_quit_request", lambda port: sent.append(port) or setattr(env, "up", False) or True)
    assert sv.cmd_stop() == "fermato" and sent == [8100]


def test_open_starts_then_opens_browser(env):
    out = sv.cmd_open()
    assert out == "dashboard aperta nel browser: http://127.0.0.1:8100/" and env.opened == ["http://127.0.0.1:8100/"]


def test_enable_disable_linux(env, tmp_path):
    assert "da solo al login" in sv.cmd_enable() and ["systemctl", "--user", "enable", "instinctt"] in env.calls
    assert "non partira' piu'" in sv.cmd_disable()
    env.systemd = False
    assert "non disponibile" in sv.cmd_enable()


def test_macos_plist_and_launchctl(env, monkeypatch, tmp_path):
    monkeypatch.setattr(sv, "_platform", lambda: "macos")
    monkeypatch.setenv("HOME", str(tmp_path / "h"))
    monkeypatch.setattr(sv.Path, "home", classmethod(lambda cls: tmp_path / "h"))
    assert "launchd" in sv.cmd_enable()
    p = tmp_path / "h/Library/LaunchAgents/com.fredrichlabs.instinctt.plist"
    t = p.read_text()
    assert "<string>service</string><string>run</string>" in t and "RunAtLoad" in t and "KeepAlive" in t
    sv.cmd_start()
    assert any(c[:2] == ["launchctl", "bootstrap"] for c in env.calls) and any(c[:2] == ["launchctl", "kickstart"] for c in env.calls)
    assert "non partira' piu'" in sv.cmd_disable() and not p.exists()


def test_windows_task_scheduler_command(env, monkeypatch):
    monkeypatch.setattr(sv, "_platform", lambda: "windows")
    sv.cmd_enable()
    c = next(c for c in env.calls if c[0] == "schtasks")
    assert c[:5] == ["schtasks", "/Create", "/TN", "Instinctt", "/SC"] and "ONLOGON" in c
    assert c[c.index("/TR") + 1] == '"/usr/bin/atlas-backend" "service" "run"'
    sv.cmd_disable()
    assert ["schtasks", "/Delete", "/TN", "Instinctt", "/F"] in env.calls


def test_logs_from_file_without_systemd(env, tmp_path):
    env.systemd = False
    assert sv.cmd_logs() == "(nessun registro ancora)"
    (tmp_path / "data").mkdir()
    (tmp_path / "data/instinctt.log").write_text("\n".join(f"riga {i}" for i in range(150)))
    out = sv.cmd_logs().splitlines()
    assert len(out) == 100 and out[-1] == "riga 149"


def test_main_dispatch_and_exit_codes(env, capsys):
    assert sv.main([]) == 0 and "instinctt <comando>" in capsys.readouterr().out
    assert sv.main(["boh"]) == 2
    assert sv.main(["status"]) == 0
    assert sv.main(["restart"]) == 0
    env.rc["systemctl --user start"] = 1
    env.up = False
    assert sv.main(["start"]) == 1


def test_custom_port_via_env(env, monkeypatch):
    monkeypatch.setenv("ATLAS_SERVICE_PORT", "8105")
    assert sv.service_port() == 8105 and "ATLAS_PORT=8105" in sv.unit_text(["x"])
    monkeypatch.setenv("ATLAS_SERVICE_PORT", "abc")
    assert sv.service_port() == 8100
