def test_health(client):
    assert client.get('/health').json()['status']=='ok'
def test_version(client):
    assert client.get('/health').json()['version']=='0.1.0'
