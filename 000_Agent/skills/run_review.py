"""Wrapper to run generate_review.py with UTF-8 encoding on Windows."""
import sys
import pathlib

# Patch pathlib.Path.read_text to default to UTF-8 on Windows
_orig_read_text = pathlib.Path.read_text
def _utf8_read_text(self, encoding=None, errors=None):
    if encoding is None:
        encoding = 'utf-8'
    return _orig_read_text(self, encoding=encoding, errors=errors)
pathlib.Path.read_text = _utf8_read_text

# Also patch open() for json.load calls
import builtins
_orig_open = builtins.open
def _utf8_open(*args, **kwargs):
    if 'encoding' not in kwargs and len(args) < 4:
        kwargs['encoding'] = 'utf-8'
    return _orig_open(*args, **kwargs)
builtins.open = _utf8_open

# Now run generate_review with the given arguments
skill_creator_path = r"C:\Users\user\AppData\Roaming\Claude\local-agent-mode-sessions\skills-plugin\d48c3ee1-9494-4fec-a6c6-2be70fc2024f\89459e4a-b1b5-4a82-9a35-2ca6bb2446ad\skills\skill-creator"
sys.path.insert(0, skill_creator_path + r"\eval-viewer")

workspace = r"D:\ClaudeFile\my-agent\000_Agent\skills\mssql-health-check-workspace\iteration-1"
output = r"D:\ClaudeFile\my-agent\000_Agent\skills\mssql-health-check-workspace\review.html"
benchmark = r"D:\ClaudeFile\my-agent\000_Agent\skills\mssql-health-check-workspace\iteration-1\benchmark.json"

sys.argv = [
    "generate_review.py",
    workspace,
    "--skill-name", "mssql-health-check",
    "--benchmark", benchmark,
    "--static", output
]

exec(open(skill_creator_path + r"\eval-viewer\generate_review.py", encoding='utf-8').read())
