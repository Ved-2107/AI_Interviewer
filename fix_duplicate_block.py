with open('interviewer/judge.py', 'r') as f:
    lines = f.readlines()

# Remove the duplicate block: lines 361-466 (1-indexed) = indices 360-465 (0-indexed)
# This is the duplicate POSITIVE EVIDENCE SCORING + CONTRADICTION DETECTION block
new_lines = lines[:360] + lines[466:]

with open('interviewer/judge.py', 'w') as f:
    f.writelines(new_lines)

print('Fixed! Removed duplicate block lines 361-466')