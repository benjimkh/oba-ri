class ObaError(Exception):
    exit_code = 1


class BrainNotFoundError(ObaError):
    exit_code = 3


class UsageError(ObaError):
    exit_code = 64
