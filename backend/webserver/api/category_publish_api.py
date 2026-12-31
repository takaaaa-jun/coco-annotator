"""COCO server-to-server route. Never expose the shared token to browser code."""
import hmac
import os

from flask import request
from flask_restplus import Resource
from mongoengine.connection import get_db

from database import CategoryModel
from .category_review import api
from ..util.category_publish import run


def create_category(name, marker):
    db = get_db()
    highest = db.category_model.find_one(sort=[('_id', -1)])
    field = CategoryModel._fields['id']
    sequence = (field.get_sequence_name() if hasattr(field, 'get_sequence_name')
                else field.sequence_name or CategoryModel._get_collection_name())
    db[field.collection_name].update_one({'_id': '{}.{}'.format(sequence, field.name)},
                                         {'$max': {'next': highest['_id'] if highest else 0}}, upsert=True)
    return CategoryModel.create_managed(name, marker).id


@api.route('/admin-publish')
class Publish(Resource):
    def post(self):
        token = os.getenv('CATEGORY_PUBLISH_TOKEN', '')
        if len(token) < 32 or not hmac.compare_digest(request.headers.get('Authorization', '').encode(),
                                                      ('Bearer ' + token).encode()):
            return {'message': 'Forbidden'}, 403
        body = request.get_json(silent=True) or {}
        try:
            data = body['blueprint']
            if str(data['datasetId']) != os.getenv('CATEGORY_REVIEW_DATASET_ID'):
                raise ValueError('COCO側の対象データセットIDと一致しません。')
            return run(get_db(), data, body['confirmation'], create_category)
        except (ValueError, KeyError, TypeError) as error:
            return {'message': str(error)}, 409
