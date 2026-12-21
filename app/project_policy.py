"""Operator-controlled project/model grants; no user-supplied authorization flags."""
import json
import os


def authorize_project(profile, project_id, local):
    # Uncredentialed loopback models remain usable without a grant.
    if local and not os.getenv(profile.api_key_env or "", ""):
        return
    try:
        grants = json.loads(os.getenv('UDF_PROJECT_MODEL_GRANTS', '{}'))
        allowed = grants.get(str(project_id), []) if isinstance(grants, dict) else []
    except ValueError:
        raise ValueError('Invalid project model grant configuration') from None
    expected = {'profile_id': profile.id, 'endpoint': profile.base_url.rstrip('/'),
                'model': profile.model, 'credential': profile.api_key_env or '',
                'cloud': not local}
    if type(project_id) is not int or project_id <= 0 or not isinstance(allowed, list) or not any(
        isinstance(g, dict) and g == expected and type(g.get('cloud')) is bool
        and type(g.get('profile_id')) is int for g in allowed
    ):
        raise ValueError('Project model grant required')
