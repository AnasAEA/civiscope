"""Run the unmodified worker entry point with timestamped log lines."""

import logging

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    from civiscope_api.worker import main

    main()
