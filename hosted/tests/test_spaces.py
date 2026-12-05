import pytest

def test_create(client,headers,sample_space_config):
    r=client.post('/v1/spaces',headers=headers,json=sample_space_config)
    assert r.status_code==201 and len(r.json()['config']['factors'])==6
@pytest.mark.parametrize('axis,limit', [('categories',32),('actions',32),('factors',64)])
def test_caps(client,headers,sample_space_config,axis,limit):
    sample_space_config[axis]=[f'{axis}_{i}' for i in range(limit+1)]
    assert client.post('/v1/spaces',headers=headers,json=sample_space_config).status_code==422
def test_duplicate(client,headers,sample_space_config):
    sample_space_config['categories'][1]='routine'
    assert client.post('/v1/spaces',headers=headers,json=sample_space_config).status_code==422
def test_blank(client,headers,sample_space_config):
    sample_space_config['factors'][0]='   '
    assert client.post('/v1/spaces',headers=headers,json=sample_space_config).status_code==422
def test_replay(client,headers,sample_space_config):
    a=client.post('/v1/spaces',headers=headers,json=sample_space_config)
    b=client.post('/v1/spaces',headers=headers,json=sample_space_config)
    assert a.status_code==201 and b.status_code==200 and a.json()==b.json()
def test_conflict(client,headers,sample_space_config):
    assert client.post('/v1/spaces',headers=headers,json=sample_space_config).status_code==201
    sample_space_config['oracle_policy']='changed'
    assert client.post('/v1/spaces',headers=headers,json=sample_space_config).status_code==409

def test_pii_axis(client,headers,sample_space_config):
    sample_space_config['actions'][0]='owner@example.com'
    response=client.post('/v1/spaces',headers=headers,json=sample_space_config)
    assert response.status_code==422 and 'owner@example.com' not in response.text
