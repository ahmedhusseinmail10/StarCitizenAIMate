def survey_decision(guards,discards):
    failed=[key for key,value in guards.items() if not value]
    if not failed:return "look"
    if failed==["fresh"] and discards<4:return "reacquire"
    return "withhold"
