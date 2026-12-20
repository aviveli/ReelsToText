# Agent versus fixed collection: comparison result

**Keep deterministic collection as the default.** The agent requested frames on all 12 reels and saved no collection steps. It added 12 controller requests. The study did not establish a quality advantage for either collection policy.

## Results

Both paths used the same multimodal scope, Zakira scene and boundary policy, Hebrew speech settings, travel profile and interpreter. The fixed schedule used the evaluation backend, not the production frame sampler.

| Set | Path | Saved replies | Total seconds | SDK requests: controller + interpreter | Input / output tokens |
| --- | --- | ---: | ---: | ---: | ---: |
| Development | Fixed | 7/8 | 577.0 | 0 + 7 | 107,666 / 14,156 |
| Development | Agent | 7/8 | 621.9 | 8 + 7 | 212,306 / 16,914 |
| Retrospective reserved | Fixed | 4/4 | 266.6 | 0 + 4 | 55,857 / 7,420 |
| Retrospective reserved | Agent | 3/4 | 312.9 | 4 + 4 | 107,879 / 8,785 |

Totals include failed runs and exclude the separate one-pair smoke test. All runs included collection. Each started with a fresh application cache. External cache state was unknown.

The controller alone accounted for 47 observed inference rounds, 157,084 input tokens and 4,359 output tokens. The interpreters accounted for 22 rounds across both paths. Provider units are not currency. The agent took about 91 more seconds overall. Local processing times varied, so this difference does not measure controller time alone.

## What explained the differences

- **Tool choices:** The agent changed the order of description and subtitle collection. It never skipped visual collection, even when the description contained the recommendations.
- **Coverage:** Both paths missed a directional sign between sampled frames. Both failed on the same development reel when scene detection reached its cap. Neither failure produced an empty answer.
- **Interpretation:** In seven of ten pairs with two saved replies, the interpreter received identical inputs. The agent path grouped itinerary details better in one reply. The fixed path named an additional ranked option but missed its rating. These differences do not establish a controller benefit.
- **Reliability:** One reserved agent reply failed validation. The fixed path produced a valid reply from identical evidence. This is a run failure, not proof of a worse collection decision.

## Limits and decision

The smoke test did not justify a controller revision. After a report write failed, the development run resumed without repeating the completed pair. With explicit approval, the study froze the unchanged configuration despite the shared frame failure. The reserved set ran once.

Prior exposure was unknown. The reserved set is retrospective, not evidence of generalization to unseen reels. Six development references and all reserved notes relied on sampled source review without independent speech verification. Citation checks were selective. Valid replies do not establish factual accuracy.

Reconsider the decision if the agent can omit costly work without losing visual facts, or reliably improve grounded recommendations on fresh cases. This comparison changes no production defaults.
