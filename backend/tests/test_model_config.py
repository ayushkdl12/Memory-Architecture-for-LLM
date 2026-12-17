from app.config import Settings


def test_role_models_fall_back_to_chat_model():
    settings = Settings(_env_file=None, ollama_chat_model="base",
                        ollama_extractor_model="", ollama_reader_model="")
    assert settings.effective_extractor_model == "base"
    assert settings.effective_reader_model == "base"


def test_role_models_override_independently():
    settings = Settings(_env_file=None, ollama_chat_model="base",
                        ollama_extractor_model="ext", ollama_reader_model="reader")
    assert settings.effective_extractor_model == "ext"
    assert settings.effective_reader_model == "reader"
    assert settings.ollama_chat_model == "base"  # chat is untouched
