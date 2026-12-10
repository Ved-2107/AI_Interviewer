with open('interviewer/judge.py', 'r') as f:
    lines = f.readlines()

# Remove lines 493-498 (1-indexed) = indices 492-497 (0-indexed)
# These are the duplicate elif block
new_lines = lines[:492] + lines[498:]

with open('interviewer/judge.py', 'w') as f:
    f.writelines(new_lines)

print('Fixed! Removed lines 493-498')