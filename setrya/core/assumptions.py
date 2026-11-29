"""Render stated provider settings without upgrading them to deletion evidence."""


_RETENTION_PREFIX = "model-provider-retention/"
RETENTION_SETTINGS = {
    "zero-data-retention": "zero data retention",
    "modified-abuse-monitoring": "modified abuse monitoring",
    "standard": "standard retention",
    "custom": "custom retention",
    "unknown": "retention setting unknown",
}


def retention_setting(item):
    value = item.get("evidence")
    if item.get("kind") != "configuration" or not isinstance(value, str):
        return None
    if not value.startswith(_RETENTION_PREFIX):
        return None
    return value.removeprefix(_RETENTION_PREFIX)


def retention_evidence(setting):
    from .inputs import require

    require(isinstance(setting, str) and setting in RETENTION_SETTINGS,
            "Choose a supported model-provider retention setting.")
    return _RETENTION_PREFIX + setting


def retention_label(setting):
    return RETENTION_SETTINGS.get(setting)
