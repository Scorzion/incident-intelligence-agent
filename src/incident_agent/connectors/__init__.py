"""Build the run's allowlist from trusted settings."""

from ..gateway import Connector
from ..settings import Settings
from .gcp import gcp_connectors
from .git import git_history
from .local import local_file, local_sql
from .remote import http_resource


def configured_tools(config: Settings) -> list[Connector]:
    """Initialize local sources first, then any explicitly configured live reads."""
    tools = [local_file(name, path) for name, path in config.files.items()]
    if config.sqlite_path:
        tools.append(local_sql(config.sqlite_path, config.sqlite_tables))
    if config.git_repo:
        tools.append(git_history(config.git_repo))
    tools.extend(http_resource(name, resource) for name, resource in config.http.items())
    if config.gcp:
        tools.extend(gcp_connectors(config.gcp))
    return tools
