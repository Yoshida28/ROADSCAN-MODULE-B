"""Loopback API for Module A and local registry clients."""
from flask import Flask, g, jsonify, request

from .core import Registry
from .ingest import quality_issues


def create_app(database='data/roadscan.sqlite3'):
    app = Flask(__name__)
    app.config['DATABASE'] = str(database)

    def registry():
        if 'registry' not in g:
            g.registry = Registry(app.config['DATABASE'])
        return g.registry

    @app.teardown_appcontext
    def close_registry(_error):
        db = g.pop('registry', None)
        if db:
            db.close()

    @app.errorhandler(ValueError)
    @app.errorhandler(KeyError)
    @app.errorhandler(TypeError)
    def invalid_input(error):
        return jsonify(error=str(error)), 400

    @app.post('/api/assessments')
    def assess():
        return jsonify(registry().assess(request.get_json()))

    @app.get('/api/records')
    def records():
        return jsonify(registry().search(request.args.get('kind'), request.args.get('query', ''),
                        min(1000,int(request.args.get('limit',200))), int(request.args.get('offset',0))))

    @app.get('/api/coverage')
    def coverage():
        return jsonify(registry().coverage())

    @app.get('/api/quality')
    def quality():
        return jsonify(quality_issues(registry()))

    @app.get('/api/documents/<identity>')
    def source(identity):
        row = registry().document_metadata(identity)
        if not row:
            return jsonify(error='Source not found'), 404
        return jsonify(row)

    # Evidence attachments and approval stay in the local operator CLI.
    return app
