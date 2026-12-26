def handle(event)
  return {"send": event["message"]} if event["type"] == "message"

  {}
end
