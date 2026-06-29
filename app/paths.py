import os

_RESOURCES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'resources')

def resource_path(filename: str) -> str:
    return os.path.join(_RESOURCES_DIR, filename)
