import pytest
from pydantic import ValidationError
from jm_hosted.models import Reference, ScoreIn, TenantCreate

def test_max_reference():
    assert len(Reference(reference_id='x'*64,reference_tags=['x']*5).reference_id)==64
@pytest.mark.parametrize('value', ['x'*65,'name with spaces','email@example.com',''])
def test_bad_reference(value):
    with pytest.raises(ValidationError): Reference(reference_id=value)
def test_six_tags():
    with pytest.raises(ValidationError): Reference(reference_id='x',reference_tags=['x']*6)
def test_extra_reference():
    with pytest.raises(ValidationError): Reference.model_validate({'reference_id':'x','note':'raw'})
def test_extra_score():
    with pytest.raises(ValidationError): ScoreIn.model_validate({'reference':{'reference_id':'x'},'category':'a','factors':{'f':.5},'extra':1})
def test_context_rejected():
    with pytest.raises(ValidationError): ScoreIn.model_validate({'context':{'raw':'data'},'category':'a','factors':{'f':.5}})
def test_cross_tenant(client,headers,sample_score_input,created_space):
    headers['X-API-Key']='demo-owner-b'
    assert client.post(f'/v1/spaces/{created_space}/score',headers=headers,json=sample_score_input).status_code==404
