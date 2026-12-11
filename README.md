# Judgment Memory

## JM v2: Entity-Aware Decision Intelligence

The hosted 2.0.0 build announces entity-aware scoring. Today, callers send factors to `score()` and report the outcome with `verify()`. Existing integrations keep the same requests and API paths: `/v1` standalone and `/jm/v1` on the combined service.

The planned pilot will let an enrolled space store facts about an entity, such as a vehicle’s odometer reading. A factor map will turn those facts into scoring inputs. Each receipt will identify the entity revision used for that decision. Entity scoring will be enabled by a pilot flag after qualification, starting with empty decision spaces.

See the [JM v2 design and pilot rollout](docs/design/jm_v2_design_v1.md).
