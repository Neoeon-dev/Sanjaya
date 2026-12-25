from plyer import notification

notification.notify(
    title="New Courses Available",
    message=f"Found new courses\nHello everyone\nThis is a test message to check if the notification works properly. Please ignore this message.\nLets go",
    timeout=10
)