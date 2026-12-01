On Error Resume Next
Dim xmlHttp
Set xmlHttp = CreateObject("MSXML2.ServerXMLHTTP.6.0")
xmlHttp.open "POST", "http://127.0.0.1:5199/api/server/stop", False
xmlHttp.setTimeouts 800, 800, 800, 800
xmlHttp.send
Set xmlHttp = Nothing
