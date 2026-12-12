"""KODEX - Automated Code & Knowledge Evaluation System.

Sistema de evaluación automatizada para cursos de informática.
App factory de Flask. Entry point: app.py (raiz) -> create_app().
"""
import os

from flask import Flask, send_from_directory, jsonify, render_template
from flask_cors import CORS
from flasgger import Swagger

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB_DIR = os.path.join(BASE_DIR, 'web')


def create_app():
    app = Flask(__name__, template_folder=os.path.join(BASE_DIR, 'templates'))
    CORS(app, headers=['Content-Type', 'X-Auth-Token', 'X-Admin-Token'])

    Swagger(app, config={
        "headers": [],
        "specs": [{
            "endpoint": 'apispec',
            "route": '/apispec.json',
            "rule_filter": lambda rule: True,
            "model_filter": lambda tag: True,
        }],
        "static_url_path": "/flasgger_static",
        "swagger_ui": True,
        "specs_route": "/docs"
    })

    from .api import bp
    app.register_blueprint(bp)

    STATIC_FILES = {'app.js', 'styles.css', 'admin.js', 'ui.js',
                    'kodex-icon.svg', 'pc-monogram.svg'}

    @app.route('/')
    def index():
        return render_template('portal.html')

    @app.route('/exam')
    def exam():
        return render_template('exam.html')

    @app.route('/admin')
    def admin():
        return render_template('admin.html')

    @app.route('/<path:filename>')
    def static_files(filename):
        if filename in STATIC_FILES:
            resp = send_from_directory(WEB_DIR, filename)
            # sin cache agresivo: el navegador revalida en cada carga
            resp.headers['Cache-Control'] = 'no-cache'
            return resp
        return jsonify({'error': 'Recurso no encontrado'}), 404

    @app.errorhandler(404)
    def not_found(e):
        return jsonify({'error': 'Recurso no encontrado'}), 404

    @app.errorhandler(500)
    def internal_error(e):
        app.logger.exception('Error interno')
        return jsonify({'error': 'Error interno del servidor'}), 500

    return app
