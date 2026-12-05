from pathlib import Path
from app.database.models import SessionLocal
from app.files.manager import FileManager
from app.instructions.versioning import InstructionManager

_file_manager = FileManager()
_instruction_manager = InstructionManager()


def get_session():
    with SessionLocal() as session:
        yield session


def get_file_manager() -> FileManager:
    return _file_manager


def get_instruction_manager() -> InstructionManager:
    return _instruction_manager
