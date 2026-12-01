def compare(frame, probe):
    """Run two samples from the same initial frame contents."""
    return probe(bytearray(frame)), probe(bytearray(frame))
