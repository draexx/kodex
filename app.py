"""Entry point de EVA. Uso: gunicorn app:app / flask --app app run"""
from eva import create_app

app = create_app()

if __name__ == '__main__':
    import os
    app.run(debug=os.environ.get('FLASK_DEBUG') == '1')
