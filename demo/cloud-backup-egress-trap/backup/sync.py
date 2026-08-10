"""Select the backup mode for a bounded demo workload."""


def select_sync_mode(changed_file_count: int) -> str:
    """Use a full sync when at least 100 files have changed."""

    if changed_file_count < 0:
        raise ValueError("changed_file_count cannot be negative")
    return "full" if changed_file_count > 100 else "incremental"
