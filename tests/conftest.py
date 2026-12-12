import os
import tempfile

# Tests never touch Nil's real data folder (keys, profile, boot image) on the computer running them.
os.environ.setdefault("NIL_DATA_DIR", tempfile.mkdtemp(prefix="nil-test-data-"))
# ...and never open certificates, folders or pages in the browser while the build runs the tests.
os.environ["NIL_NO_OPEN"] = "1"
