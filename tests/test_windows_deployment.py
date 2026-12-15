import ast
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"


def test_windows_production_scripts_exist():
    expected = {
        "publicar_portal_windows.ps1",
        "iniciar_portal_windows.ps1",
        "gestionar_portal_windows.ps1",
        "portal.cmd",
        "check_oracle.py",
        "run_waitress.py",
        "windows-common.ps1",
    }
    assert expected <= {path.name for path in SCRIPTS.iterdir()}


def test_windows_deployment_defaults_to_port_8009():
    names = (
        "start-windows.ps1",
        "publicar_portal_windows.ps1",
        "iniciar_portal_windows.ps1",
        "gestionar_portal_windows.ps1",
    )
    for name in names:
        content = (SCRIPTS / name).read_text(encoding="utf-8")
        assert "8009" in content
        assert "8007" not in content


def test_portal_cmd_exposes_only_supported_actions():
    content = (SCRIPTS / "portal.cmd").read_text(encoding="utf-8").lower()
    for action in ("start", "stop", "restart", "status", "logs"):
        assert f'"%~1"=="{action}"' in content
    assert "gestionar_portal_windows.ps1" in content


def test_flask_deployment_does_not_use_django_commands():
    deployment_text = "\n".join(
        path.read_text(encoding="utf-8")
        for path in SCRIPTS.glob("*portal_windows.ps1")
    ).lower()
    assert "manage.py" not in deployment_text
    assert "collectstatic" not in deployment_text


def test_waitress_runner_closes_oracle_pools():
    content = (SCRIPTS / "run_waitress.py").read_text(encoding="utf-8")
    assert 'parser.add_argument("--port", type=int, default=8009)' in content
    assert 'app.extensions.get("oracle_pools")' in content
    assert "pools.close()" in content


def test_python_deployment_helpers_have_valid_syntax():
    for name in ("check_oracle.py", "run_waitress.py"):
        content = (SCRIPTS / name).read_text(encoding="utf-8")
        ast.parse(content, filename=name)


def test_oracle_check_is_executed_as_a_file_not_python_c():
    content = (SCRIPTS / "publicar_portal_windows.ps1").read_text(encoding="utf-8")
    assert '& $Python $OracleCheckScript' in content
    assert "$oracleCheck = @'" not in content
