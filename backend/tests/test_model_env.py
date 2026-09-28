"""JR-A01: shared model-env resolution (dotenv + CPA aliases) contracts."""

from pathlib import Path

import pytest


def _write_env(path: Path, **values: str) -> Path:
    path.write_text("\n".join(f"{key}={value}" for key, value in values.items()) + "\n")
    return path


def test_resolution_priority_matrix_env_beats_file_native_beats_alias(tmp_path):
    from app.core.model_env import resolve_model_env

    env_file = _write_env(
        tmp_path / ".env",
        CPA_BASE_URL="https://alias-file.test/v1",
        CPA_API_KEY="alias-file-key",
        CPA_MODELS="alias-file-model",
    )
    (tmp_path / "backend.env").write_text("")  # unused second path slot

    # 1. Process env native beats everything.
    resolved = resolve_model_env(
        environ={
            "RDTOOLS_AI__PROVIDERS__OPENAI__API_BASE": "https://native-env.test/v1",
            "CPA_BASE_URL": "https://alias-env.test/v1",
        },
        paths=(env_file,),
    )
    assert resolved["api_base"] == "https://native-env.test/v1"

    # 2. Process env alias beats file (native or alias).
    resolved = resolve_model_env(
        environ={"CPA_API_KEY": "alias-env-key"}, paths=(env_file,),
    )
    assert resolved["api_key"] == "alias-env-key"

    # 3. File native beats file alias.
    file_native = _write_env(
        tmp_path / "native.env",
        RDTOOLS_AI__PROVIDERS__OPENAI__MODEL="native-file-model",
        CPA_MODELS="alias-file-model",
    )
    resolved = resolve_model_env(environ={}, paths=(file_native,))
    assert resolved["model"] == "native-file-model"

    # 4. File alias is the last resort.
    resolved = resolve_model_env(environ={}, paths=(env_file,))
    assert resolved["model"] == "alias-file-model"


def test_empty_values_never_mask_lower_sources(tmp_path):
    from app.core.model_env import resolve_model_env

    env_file = _write_env(tmp_path / ".env", CPA_API_KEY="file-key")
    resolved = resolve_model_env(environ={"CPA_API_KEY": "  "}, paths=(env_file,))
    assert resolved["api_key"] == "file-key"

    resolved = resolve_model_env(environ={}, paths=(tmp_path / "missing.env",))
    assert resolved == {"api_base": "", "api_key": "", "model": ""}


def test_missing_values_leave_defaults_and_env_sources_without_dotenv(tmp_path):
    from app.core.model_env import resolve_model_env

    # environ=None reads the real process environment — in tests conftest
    # sets RDTOOLS_DOTENV_DISABLED=1, so developer .env files are ignored
    # even though this repository actually ships one at its root.
    resolved = resolve_model_env()
    assert resolved["api_key"] == ""


def test_multi_model_cpa_models_is_actionable_and_never_leaks_the_key(tmp_path):
    from app.core.config import Settings
    from app.core.model_env import ModelEnvError, require_single_model, resolve_model_env

    env_file = _write_env(
        tmp_path / ".env",
        CPA_BASE_URL="https://multi.test/v1",
        CPA_API_KEY="secret-multi-key",
        CPA_MODELS="vendor/one vendor/two",
    )
    resolved = resolve_model_env(environ={}, paths=(env_file,))
    with pytest.raises(ModelEnvError) as excinfo:
        require_single_model(resolved["model"])
    message = str(excinfo.value)
    assert "RDTOOLS_AI__PROVIDERS__OPENAI__MODEL" in message
    assert "secret-multi-key" not in message
    assert "vendor/one" not in repr(excinfo)

    # Settings surfaces the same actionable error at construction time.
    import app.core.model_env as model_env_module

    original = model_env_module.default_dotenv_paths
    import app.core.config as config_module

    config_module_default = config_module.resolve_model_env
    try:
        # Settings resolves via model_env's default paths; point them at tmp.
        model_env_module.default_dotenv_paths = lambda: (env_file,)
        config_module.resolve_model_env = lambda **_: model_env_module.resolve_model_env(
            environ={}, paths=(env_file,)
        )
        with pytest.raises(ModelEnvError):
            Settings()
    finally:
        model_env_module.default_dotenv_paths = original
        config_module.resolve_model_env = config_module_default


def test_default_paths_are_anchored_to_config_location_not_cwd(tmp_path, monkeypatch):
    from app.core.model_env import backend_dir, default_dotenv_paths, repo_root

    monkeypatch.chdir(tmp_path)  # resolution must not depend on cwd
    assert backend_dir().name == "backend"
    assert repo_root() == backend_dir().parent
    paths = default_dotenv_paths()
    assert paths[0] == backend_dir() / ".env"
    assert paths[1] == repo_root() / ".env"


def test_dotenv_disabled_switch_ignores_developer_env_files(tmp_path, monkeypatch):
    from app.core.config import Settings
    import app.core.config as config_module
    import app.core.model_env as model_env_module

    fake = _write_env(
        tmp_path / ".env",
        CPA_BASE_URL="https://fake.test/v1",
        CPA_API_KEY="fake-key",
        CPA_MODELS="fake-model",
    )
    monkeypatch.setenv("RDTOOLS_DOTENV_DISABLED", "1")

    # Even with a (fake) developer .env present, resolution returns nothing.
    # environ=None reads the real process environment, which has the switch set.
    assert model_env_module.resolve_model_env(paths=(fake,)) == {
        "api_base": "", "api_key": "", "model": "",
    }

    original = config_module.resolve_model_env
    try:
        config_module.resolve_model_env = lambda **_: model_env_module.resolve_model_env(
            paths=(fake,)
        )
        settings = Settings()
        assert settings.ai.providers.openai.api_key == ""
    finally:
        config_module.resolve_model_env = original


def test_settings_source_applies_resolved_values_without_shadowing_env(tmp_path):
    import app.core.config as config_module
    import app.core.model_env as model_env_module

    env_file = _write_env(
        tmp_path / ".env",
        CPA_BASE_URL="https://dotenv.test/v1",
        CPA_API_KEY="dotenv-key",
        CPA_MODELS="dotenv-model",
    )
    original = config_module.resolve_model_env
    try:
        config_module.resolve_model_env = lambda **_: model_env_module.resolve_model_env(
            environ={}, paths=(env_file,)
        )
        settings = config_module.Settings()
        provider = settings.ai.providers.openai
        assert provider.api_key == "dotenv-key"
        assert provider.model == "dotenv-model"
        assert provider.api_base == "https://dotenv.test/v1"
    finally:
        config_module.resolve_model_env = original


def test_load_model_config_results_match_the_previous_implementation(tmp_path):
    from evals.config import EvalConfigError, load_model_config

    env_file = _write_env(
        tmp_path / ".env",
        CPA_BASE_URL="https://example.test/v1/",
        CPA_API_KEY="secret-evals-key",
        CPA_MODELS="vendor/model",
    )
    config = load_model_config(env_file, environ={})
    assert config.api_base == "https://example.test/v1"  # trailing slash stripped
    assert config.model == "vendor/model"
    assert config.api_key == "secret-evals-key"
    assert "secret-evals-key" not in repr(config)

    # Explicit --model bypasses a multi-model CPA_MODELS value.
    multi = _write_env(
        tmp_path / "multi.env",
        CPA_BASE_URL="https://example.test/v1",
        CPA_API_KEY="secret-evals-key",
        CPA_MODELS="vendor/one vendor/two",
    )
    config = load_model_config(multi, environ={}, model="vendor/two")
    assert config.model == "vendor/two"

    with pytest.raises(EvalConfigError):
        load_model_config(multi, environ={})
