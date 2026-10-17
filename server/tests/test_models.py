from core.models import Issue, Job, Lecture, Project, Scene, SourceSlide, Version


def test_full_chain_roundtrip(session):
    p = Project(title="네트워크", settings={"voice": "v1"})
    session.add(p)
    session.flush()
    slide = SourceSlide(project_id=p.id, index=1, elements=[{"id": "e1", "text": "물리"}])
    v = Version(project_id=p.id)
    session.add_all([slide, v])
    session.flush()
    lec = Lecture(version_id=v.id, order=1, title="1강")
    session.add(lec)
    session.flush()
    scene = Scene(
        lecture_id=lec.id,
        source_slide_id=slide.id,
        order=1,
        content={"layout": "steps", "elements": [{"id": "e1", "type": "step", "text": "물리"}]},
        cues=[{"t": 1.82, "target": "e1", "action": "highlight"}],
    )
    session.add(scene)
    session.flush()
    session.add_all(
        [
            Issue(version_id=v.id, scene_id=scene.id, code="too_much_text"),
            Job(version_id=v.id, scene_id=scene.id, type="TTS"),
        ]
    )
    session.commit()
    session.expire_all()

    got = session.get(Scene, scene.id)
    assert got.mode == "redesign"
    assert got.status == "pending"
    assert got.content["elements"][0]["id"] == "e1"
    assert got.cues[0]["target"] == "e1"
    assert session.get(SourceSlide, slide.id).elements[0]["text"] == "물리"
    assert session.get(Project, p.id).settings == {"voice": "v1"}
    assert session.query(Issue).one().overridden is False
    assert session.query(Job).one().cost_usd == 0.0
