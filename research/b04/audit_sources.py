"""Check an in-memory inventory against expected membership and reservations."""

def verify(groups, reservations, entries):
    if not isinstance(reservations,list) or not all(isinstance(s,str) and s for s in reservations):
        raise ValueError("invalid reservations")
    expected = {(group,path,digest) for group,paths in groups.items() for path,digest in paths.items()}
    if {s.strip().casefold() for s in reservations}.intersection(g.casefold() for g in groups):
        raise ValueError("reserved session in frozen inventory")
    if len(entries) != len(expected) or set(entries) != expected:
        raise ValueError("missing, repeated, relocated or unexpected archive entry")
    return len(entries)
