"""A single process-wide lock serializing every call into the DDS native
library (endplay's dealer.generate_deals and dds.solve_board). The library
is not safe to call concurrently from multiple Python threads -- two
suggestion jobs running at once (e.g. a superseded job still finishing while
a fresh one starts after an undo or a tricks-needed change) corrupted DDS's
internal state and surfaced as a native "Sum X is not four" error, with the
older job sometimes appearing to hang."""
import threading

dds_native_lock = threading.Lock()
