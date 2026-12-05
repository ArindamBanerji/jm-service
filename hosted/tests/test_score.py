import json
import pytest

def post(client,headers,created_space,body):
    return client.post(f'/v1/spaces/{created_space}/score',headers=headers,json=body)
def test_score(client,headers,created_space,sample_score_input):
    r=post(client,headers,created_space,sample_score_input)
    assert r.status_code==201 and len(r.json()['ranked'])==5
def test_order(client,headers,created_space,sample_score_input):
    p=[x['probability'] for x in post(client,headers,created_space,sample_score_input).json()['ranked']]
    assert p==sorted(p,reverse=True)
def test_unknown_category(client,headers,created_space,sample_score_input):
    sample_score_input['category']='other'
    assert post(client,headers,created_space,sample_score_input).status_code==422
def test_unknown_factor(client,headers,created_space,sample_score_input):
    sample_score_input['factors']['unknown']=.3
    assert post(client,headers,created_space,sample_score_input).status_code==422
@pytest.mark.parametrize('value',[-.1,1.1,float('nan'),float('inf'),True])
def test_bad_factor(client,headers,created_space,sample_score_input,value):
    sample_score_input['factors']['tech']=value
    raw=json.dumps(sample_score_input)
    r=client.post(f"/v1/spaces/{created_space}/score",headers={**headers,"Content-Type":"application/json"},content=raw)
    assert r.status_code==422
    assert 'nan' not in r.text.lower() and 'inf' not in r.text.lower()
def test_cold_parity(client,headers,created_space,sample_score_input):
    r=post(client,headers,created_space,sample_score_input)
    assert r.json()['action']==r.json()['ranked'][0]['action']
    assert len(client.app.state.scores)==1
def test_replay(client,headers,created_space,sample_score_input):
    a=post(client,headers,created_space,sample_score_input)
    b=post(client,headers,created_space,sample_score_input)
    assert a.status_code==201 and b.status_code==200 and a.json()==b.json()

def test_pii_reference_tag(client,headers,created_space,sample_score_input):
    sample_score_input['reference']['reference_tags']=['123456789']
    response=post(client,headers,created_space,sample_score_input)
    assert response.status_code==422 and '123456789' not in response.text
