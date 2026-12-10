with open('interviewer/judge.py', 'r') as f:
    lines = f.readlines()

# Remove duplicate block at lines 493-498 (0-indexed: 492-497)
# Keep lines 0-491 (0-indexed: 0-491), skip 492-497, keep from 498 onwards
new_lines = lines[:492] + lines[498:]

with open('interviewer/judge.py', 'w') as f:
    f.writelines(lines[:492] + lines[498:])

print('Done - removed duplicate block')