# Instructions to Run

### Create a virtual environment
- windows
```cmd
    python -m venv .venv
```
- linux/max
```bash
    python3 -m venv .venv
```

### Activate venv

- windows
```cmd
    .venv\Scripts\Activate
```

- linux\mac
```bash
    source .venv/bin/activate
```
- Install libraries through requirements.txt

```
    pip install -r requirements.txt
    playwright install chromium
```

### Run the Python Script

- windows
```cmd
    python main.py
```

- linux/mac
```bash
    python3 main.py
```

### Login

It pops a chromium browser which asks you to login. After logging in don't close the browser, keep it open forever, it only eats few MB of your RAM. After logging in come to the terminal where you ran the script, click enter without closing the browser

### Enjoy the Services

After this you can keep running it in the background and don't close the terminal or browser session, if you close the browser or terminal you should repeat the steps from "Run the Python Script"

Here, by browser session I mean the pop up you get

### Thank you

