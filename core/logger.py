"""Configuração central de logging do aluno-sync."""

import logging
from datetime import datetime, timezone
from pathlib import Path


def setup_logger() -> logging.Logger:
    """Configura o logger principal sem duplicar handlers.

    Quando o runner já configurou o logger raiz, reutiliza seus handlers para
    manter a captura consolidada. Na execução isolada, cria arquivo e console.
    """
    logger = logging.getLogger("lyceum_sync")
    logger.setLevel(logging.INFO)
    logger.propagate = True
    if logger.handlers or logging.getLogger().handlers:
        return logger

    root = Path(__file__).resolve().parent.parent
    log_path = root / f"sync_{datetime.now(timezone.utc):%Y%m%d}.log"
    formatter = logging.Formatter(
        "%(asctime)s - %(levelname)s - %(name)s - %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    file_handler = logging.FileHandler(log_path, encoding="utf-8")
    file_handler.setFormatter(formatter)
    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)
    logger.addHandler(file_handler)
    logger.addHandler(console_handler)
    return logger


logger = setup_logger()
