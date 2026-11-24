from etl_snapshot import rilogging


def logger() -> rilogging.BoundLogger | None:
    try:
        return rilogging.get_logger()
    except RuntimeError:
        # Library code must not force callers to configure logging.
        return None
