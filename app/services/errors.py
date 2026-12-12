class ServiceError(Exception):
    pass


class NotFoundError(ServiceError):
    pass


class ConflictError(ServiceError):
    pass


class UnsupportedFileError(ServiceError):
    pass


class FileTooLargeError(ServiceError):
    pass


class EmptyFileError(ServiceError):
    pass


class QuotaExceededError(ServiceError):
    pass
