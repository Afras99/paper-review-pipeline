Two reviews of the same paper are given, an older and a newer one. Match their weaknesses by root cause, not wording.

Return:
{
 "matched": [{"old": "short name of the old weakness", "new": "short name of the new one", "status": "same"|"weaker"|"stronger"}],
 "only_old": [{"weakness": str, "likely_reason": "fixed in the paper"|"missed by the newer review"|"unclear", "why": str}],
 "only_new": [{"weakness": str, "why": str}],
 "summary": "three sentences on what changed"
}
Use the paper text, if given, to decide whether something was fixed or missed.
