def plausible(value,previous):
    # Permit stationary observations to be measured; they cannot authorize progress.
    return 2<=value<=250 and (previous is None or -.35<=previous-value<=4.)
