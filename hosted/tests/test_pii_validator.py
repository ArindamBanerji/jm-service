import pytest
from jm_hosted.common.pii_validator import validate_fields

def rules(value):
    return {v.rule for v in validate_fields({'reference':{'reference_id':value}})}
def test_clean():
    assert not rules('svc-apt-2024-03-15-001')
@pytest.mark.parametrize('value,rule',[('a@example.com','email'),('123-45-6789','ssn'),('123456789','ssn'),('415-555-1234','phone'),('4111 1111 1111 1111','card')])
def test_detect(value,rule):
    items=validate_fields({'reference':{'reference_tags':[value]}})
    assert rule in {v.rule for v in items}
    assert all(value not in repr(v) and v.field=='reference.reference_tags[0]' for v in items)
@pytest.mark.parametrize('value',[40.7128,'20240315',[40.7128,-74.0060,3,4]])
def test_safe(value):
    assert not validate_fields({'reference':{'reference_tags':[value]}})
def test_unicode():
    assert 'email' in rules('a@exampℓe.com')
