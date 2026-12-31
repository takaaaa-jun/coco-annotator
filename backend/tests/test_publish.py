"""Test category publishing against mongomock without starting Flask."""
import sys
import types
from pathlib import Path

import pytest

mongomock = pytest.importorskip("mongomock")
# Load the actual COCO helpers without importing the Flask application.
package = types.ModuleType("publish_helpers")
package.__path__ = [str(Path(__file__).resolve().parents[1] / "webserver/util")]
sys.modules[package.__name__] = package
from publish_helpers.category_publish import run, fingerprint


@pytest.fixture
def sample():
    db = mongomock.MongoClient().test
    old = dict(version="old", datasetId=2, managedTaxonomy="check-annotator",
               sourceCategories=[dict(id=40, name="旧", externalIds=[96])],
               targetCategories=[dict(id=50, name="親", managedKey="5:a")],
               mappings=[dict(sourceCategoryId=40, targetCategoryId=50)])
    db.dataset_model.insert_one(dict(_id=2, name="food", categories=[50], category_review_catalog=old))
    db.category_model.insert_one(dict(_id=40, name="旧"))
    db.category_model.insert_one(dict(_id=50, name="親", supercategory="", metadata={
        "check_annotator": dict(key="5:a", taxonomy="check-annotator", parentKey=None, description="")}))
    db.annotation_model.insert_one(dict(_id=1, category_id=50))
    data = dict(schemaVersion=1, taxonomy="check-annotator", datasetId=2, datasetName="food",
                source=dict(code="x"), sourceCategories=[dict(externalId=96, name="旧")],
                targetCategories=[dict(key="5:a", name="新しい親", description="", parentKey=None),
                                  dict(key="6:b", name="子", description="追加", parentKey="5:a")],
                mappings=[dict(sourceExternalId=96, targetKey="6:b", candidateTargetKeys=["6:b", "5:a"],
                               requiresChoice=True)])
    data["version"] = fingerprint(data)

    def create(name, marker):
        db.category_model.insert_one(dict(_id=60, name=name, supercategory=marker["parentName"],
                                          metadata={"check_annotator": marker}))
        return 60

    return db, data, create


def test_review_and_apply(sample):
    db, data, create = sample
    preview = run(db, data, "", create)
    assert db.category_model.count_documents({}) == 2
    with pytest.raises(ValueError):
        run(db, data, "stale", create)
    assert run(db, data, preview["confirmation"], create)["applied"]
    catalog = db.dataset_model.find_one()["category_review_catalog"]
    assert catalog["mappings"][0]["candidateTargetCategoryIds"] == [60, 50]
    assert catalog["mappings"][0]["requiresChoice"]
    assert db.category_model.find_one({"_id": 50})["name"] == "新しい親"
    assert db.annotation_model.find_one() == {"_id": 1, "category_id": 50}
    assert run(db, data, "", create)["changes"] == []


def test_busy_and_rollback(sample, monkeypatch):
    db, data, create = sample
    preview = run(db, data, "", create)
    db.image_model.insert_one(dict(dataset_id=2, annotating=[1]))
    with pytest.raises(ValueError):
        run(db, data, preview["confirmation"], create)
    db.image_model.delete_many({})
    original = db.dataset_model.update_one
    def reject(selector, update):
        if "categories" in selector:
            return types.SimpleNamespace(matched_count=0)
        return original(selector, update)
    monkeypatch.setattr(db.dataset_model, "update_one", reject)
    with pytest.raises(ValueError):
        run(db, data, preview["confirmation"], create)
    assert db.category_model.count_documents({}) == 2
    assert db.category_model.find_one({"_id": 50})["name"] == "親"
    assert "category_sync_lock" not in db.dataset_model.find_one()
