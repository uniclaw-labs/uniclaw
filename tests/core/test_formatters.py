"""Test log formatters for JSON and console output."""

import json
import logging

import pytest

from uniclaw.logging.formatters import ConsoleFormatter, JSONFormatter


class TestJSONFormatter:
    def test_basic_log_entry(self):
        fmt = JSONFormatter()
        record = logging.LogRecord(
            name="uniclaw.main",
            level=logging.INFO,
            pathname="main.py",
            lineno=1,
            msg="Server started on port %d",
            args=(8100,),
            exc_info=None,
        )
        output = fmt.format(record)
        data = json.loads(output)
        assert data["level"] == "INFO"
        assert data["logger"] == "uniclaw.main"
        assert data["message"] == "Server started on port 8100"
        assert "timestamp" in data

    def test_exception_included(self):
        fmt = JSONFormatter()
        try:
            raise ValueError("test error")
        except ValueError:
            import sys
            exc_info = sys.exc_info()

        record = logging.LogRecord(
            name="test",
            level=logging.ERROR,
            pathname="test.py",
            lineno=1,
            msg="Something failed",
            args=(),
            exc_info=exc_info,
        )
        output = fmt.format(record)
        data = json.loads(output)
        assert "exception" in data
        assert "ValueError" in data["exception"]

    def test_extra_fields_included(self):
        fmt = JSONFormatter()
        record = logging.LogRecord(
            name="test",
            level=logging.INFO,
            pathname="test.py",
            lineno=1,
            msg="Action executed",
            args=(),
            exc_info=None,
        )
        record.provider = "kia"
        record.vehicle_id = "TEST123"
        record.action = "lock"
        output = fmt.format(record)
        data = json.loads(output)
        assert data["provider"] == "kia"
        assert data["vehicle_id"] == "TEST123"
        assert data["action"] == "lock"

    def test_no_exception_when_exc_info_none(self):
        fmt = JSONFormatter()
        record = logging.LogRecord(
            name="test",
            level=logging.WARNING,
            pathname="test.py",
            lineno=1,
            msg="Warning",
            args=(),
            exc_info=None,
        )
        data = json.loads(fmt.format(record))
        assert "exception" not in data


class TestConsoleFormatter:
    def test_info_level_format(self):
        fmt = ConsoleFormatter()
        record = logging.LogRecord(
            name="uniclaw.main",
            level=logging.INFO,
            pathname="main.py",
            lineno=1,
            msg="Started",
            args=(),
            exc_info=None,
        )
        output = fmt.format(record)
        assert "INFO" in output
        assert "[uniclaw.main]" in output
        assert "Started" in output
        # Should contain ANSI color codes
        assert "\033[32m" in output  # green for INFO
        assert "\033[0m" in output   # reset

    def test_error_level_format(self):
        fmt = ConsoleFormatter()
        record = logging.LogRecord(
            name="test",
            level=logging.ERROR,
            pathname="test.py",
            lineno=1,
            msg="Error occurred",
            args=(),
            exc_info=None,
        )
        output = fmt.format(record)
        assert "\033[31m" in output  # red for ERROR

    def test_debug_level_format(self):
        fmt = ConsoleFormatter()
        record = logging.LogRecord(
            name="test",
            level=logging.DEBUG,
            pathname="test.py",
            lineno=1,
            msg="Debug message",
            args=(),
            exc_info=None,
        )
        output = fmt.format(record)
        assert "\033[36m" in output  # cyan for DEBUG

    def test_timestamp_in_output(self):
        fmt = ConsoleFormatter()
        record = logging.LogRecord(
            name="test",
            level=logging.INFO,
            pathname="test.py",
            lineno=1,
            msg="Hello",
            args=(),
            exc_info=None,
        )
        output = fmt.format(record)
        # Timestamp should be in HH:MM:SS format
        parts = output.split()
        assert ":" in parts[0]
