import re
import pytest
from app.core.curriculum_config import curriculum_config

def test_legacy_regex_false_positives():
    """
    Demonstrates that the legacy unconstrained regex falsely matched:
    - Naked numbers (1, 2, 10)
    - Course codes (CS101, CI3012)
    - Room names (L1..L5)
    """
    legacy_regex = re.compile(r'^(?:BATCH[\s_-]*)?([A-Z]+\d+|\d+[A-Z]*)$')

    false_positive_numbers = ["1", "2", "10"]
    for num in false_positive_numbers:
        assert legacy_regex.match(num) is not None, f"Legacy regex should have falsely matched '{num}'"

    false_positive_courses = ["CS101", "CI3012"]
    for course in false_positive_courses:
        assert legacy_regex.match(course) is not None, f"Legacy regex should have falsely matched '{course}'"

    false_positive_rooms = ["L1", "L2", "L5"]
    for room in false_positive_rooms:
        assert legacy_regex.match(room) is not None, f"Legacy regex should have falsely matched '{room}'"

def test_strict_batch_header_rejections():
    """
    Verifies that the new strict validator rejects all false-positive inputs.
    """
    # 1. Reject plain integers
    assert not curriculum_config.is_valid_batch_header("1")
    assert not curriculum_config.is_valid_batch_header("2")
    assert not curriculum_config.is_valid_batch_header("10")
    assert not curriculum_config.is_valid_batch_header(1)
    assert not curriculum_config.is_valid_batch_header(10)

    # 2. Reject course codes
    assert not curriculum_config.is_valid_batch_header("CS101")
    assert not curriculum_config.is_valid_batch_header("CI3012")
    assert not curriculum_config.is_valid_batch_header("IT201")
    assert not curriculum_config.is_valid_batch_header("ME405")

    # 3. Reject room codes and lab identifiers
    assert not curriculum_config.is_valid_batch_header("L1")
    assert not curriculum_config.is_valid_batch_header("L2")
    assert not curriculum_config.is_valid_batch_header("L5")
    assert not curriculum_config.is_valid_batch_header("CR1")
    assert not curriculum_config.is_valid_batch_header("LAB2")
    assert not curriculum_config.is_valid_batch_header("LH1")

    # 4. Reject table metrics / column headers
    assert not curriculum_config.is_valid_batch_header("L")
    assert not curriculum_config.is_valid_batch_header("P")
    assert not curriculum_config.is_valid_batch_header("T")
    assert not curriculum_config.is_valid_batch_header("TOTAL")
    assert not curriculum_config.is_valid_batch_header("SIGN")
    assert not curriculum_config.is_valid_batch_header("IP")
    assert not curriculum_config.is_valid_batch_header("PROJ")
    assert not curriculum_config.is_valid_batch_header("SR.NO")

    # 5. Reject formula cells
    assert not curriculum_config.is_valid_batch_header("=SUM(A1:A5)")

def test_strict_batch_header_acceptances():
    """
    Verifies that valid batch headers are recognized accurately.
    """
    # Standard single-letter batch identifiers
    valid_batches = [
        "B1", "B2", "B3", "B4",
        "I1", "I2", "I3", "I4",
        "P1", "P2", "P3", "P4", "P5",
        "A1", "A2", "A3",
        "C1", "C2", "C3", "C4"
    ]
    for b in valid_batches:
        assert curriculum_config.is_valid_batch_header(b), f"Expected '{b}' to be accepted as valid batch"

    # Explicit batch headers
    valid_explicit = [
        "BATCH 1", "BATCH 2", "BATCH-1", "BATCH_B1", "BATCH A"
    ]
    for b in valid_explicit:
        assert curriculum_config.is_valid_batch_header(b), f"Expected '{b}' to be accepted as explicit batch"

    # Section headers
    valid_sections = [
        "SEC-A", "SEC-1", "SEC A", "SEC 1", "SECTION A"
    ]
    for s in valid_sections:
        assert curriculum_config.is_valid_batch_header(s), f"Expected '{s}' to be accepted as section"
