-- AJANS Studio launcher: one-click Start / Stop / Dashboard for the autonomous squad.
-- Build: ./tools/launcher/build_launcher.sh  (creates ~/Desktop/AJANS.app)

property projectDir : (POSIX path of (path to home folder)) & "ajans" -- set to your clone
property envPath : "export PATH=/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:/usr/bin:/bin:/usr/sbin:/sbin; "
property logFile : projectDir & "/collaboration/metrics/launcher.log"

on sh(cmd)
	return do shell script envPath & cmd
end sh

on engineRunning()
	try
		sh("tmux has-session -t ajans-engine 2>/dev/null && echo yes || echo no")
		return (result is "yes")
	on error
		return false
	end try
end engineRunning

on statusText()
	if engineRunning() then
		try
			set working to sh("cd " & quoted form of projectDir & " && python3 -c \"import json,glob;print(sum(1 for f in glob.glob('collaboration/metrics/*.json') if f.split('/')[-1].split('.')[0] in ('lead','designer','security','backend','frontend','qa','devops','media') and json.load(open(f)).get('status')=='working'))\" 2>/dev/null")
		on error
			set working to "?"
		end try
		return "🟢 Studio is RUNNING  ·  " & working & " agent(s) working right now"
	else
		return "⚪️ Studio is STOPPED"
	end if
end statusText

on startStudio()
	sh("cd " & quoted form of projectDir & " && NO_ATTACH=1 ./setup_and_run.sh > " & quoted form of logFile & " 2>&1 &")
	delay 6
	display notification "Leo and the squad are starting. Dashboard: http://localhost:3333" with title "AJANS Studio" subtitle "Started"
end startStudio

on stopStudio()
	sh("cd " & quoted form of projectDir & " && ./stop_engine.sh >> " & quoted form of logFile & " 2>&1")
	display notification "All agents stopped. Checkpoints are saved." with title "AJANS Studio" subtitle "Stopped"
end stopStudio

on openDashboard()
	try
		sh("lsof -tiTCP:3333 -sTCP:LISTEN >/dev/null 2>&1 || (cd " & quoted form of projectDir & " && ./run_dashboard.sh >> " & quoted form of logFile & " 2>&1)")
	end try
	open location "http://localhost:3333"
end openDashboard

on run
	-- Note: "running" is a reserved AppleScript property; never use it as a variable name.
	set studioIsUp to engineRunning()
	if studioIsUp then
		set choices to {"Stop Studio", "Restart", "Open Dashboard"}
		set defaultChoice to "Open Dashboard"
	else
		set choices to {"Cancel", "Open Dashboard", "Start Studio"}
		set defaultChoice to "Start Studio"
	end if
	set reply to display dialog (statusText() & return & return & "Leo (Claude) + 7 specialists · account pool with automatic Gemini failover · Nova marketing autopilot") ¬
		with title "AJANS Studio" buttons choices default button defaultChoice with icon note
	set picked to button returned of reply
	if picked is "Start Studio" then
		startStudio()
		openDashboard()
	else if picked is "Stop Studio" then
		stopStudio()
	else if picked is "Restart" then
		stopStudio()
		startStudio()
		openDashboard()
	else if picked is "Open Dashboard" then
		openDashboard()
	end if
end run
