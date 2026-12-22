"""Use the same consent form as a new participant, without cookies."""
import re


def issue(client):
    page = client.get('/consent')
    token = re.search(r'name="token" value="([^"]+)"', page.text).group(1)
    return client.post('/api/code', json={'decision': 'agree', 'token': token})
