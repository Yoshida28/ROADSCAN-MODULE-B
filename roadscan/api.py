"""Loopback API for Module A and local registry clients."""
from io import BytesIO
from gzip import compress
from flask import Flask, g, jsonify, request, send_file

from .map_api import map_segments, map_zones, osm_details, segment_details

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

    @app.get('/')
    def road_map():
        return app.send_static_file('map.html')

    @app.get('/api/map/segments')
    @app.get('/api/map/osm')
    def road_map_segments():
        kind = 'osm' if request.path.endswith('/osm') else 'segment'
        response = jsonify(map_segments(registry(), kind, request.args.get('simplified') == '1'))
        response.headers['Vary'] = 'Accept-Encoding'
        if request.accept_encodings['gzip'] > 0:
            response.set_data(compress(response.get_data(), compresslevel=4))
            response.headers['Content-Encoding'] = 'gzip'
        return response

    @app.get('/api/map/zones')
    def road_map_zones():
        return jsonify(map_zones(registry()))

    @app.get('/api/map/osm/<path:identity>')
    def road_map_osm(identity):
        result = osm_details(registry(), identity)
        if result is None:
            return jsonify(error='OSM way not found'), 404
        return jsonify(result)

    @app.get('/api/map/segments/<path:identity>')
    def road_map_details(identity):
        result = segment_details(registry(), identity)
        if result is None:
            return jsonify(error='Road segment not found'), 404
        return jsonify(result)

    @app.get('/api/documents/<identity>/download')
    def download_source(identity):
        document = registry().document(identity)
        if document is None:
            return jsonify(error='Source not found'), 404
        return send_file(BytesIO(document['content']), as_attachment=True, download_name=document['filename'],
                         mimetype='application/octet-stream')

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
