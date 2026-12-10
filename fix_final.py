with open('interviewer/judge.py', 'r') as f:
    content = f.read()

# Remove the duplicate block (lines 493-498 in the file)
# The duplicate starts with "        elif meaningful_anchor_count >= max(1, len(meaningful_anchors) * 0.6)..."
# and ends with "            return \"absent\", quotes\n"
# followed by a blank line and "def guard_label"

# Find the duplicate block
content = open('interviewer/judge.py', 'r').read()

# Find the duplicate block
duplicate_start = content.find('        elif meaningful_anchor_count >= max(1, len(meaningful_anchors) * 0.6) or (matched_weight >= len(meaningful_anchors) * 0.6 and meaningful_anchor_count > 0):\n            return "present", quotes\n        elif meaningful_anchor_count >= max(1, len(meaningful_anchors) * 0.3) or (matched_weight >= len(meaningful_anchors) * 0.3 and meaningful_anchor_count > 0):\n            return "partial", quotes\n        else:\n            return "absent", quotes\n')

if content.count('        elif meaningful_anchor_count >= max(1, len(meaningful_anchors) * 0.6) or (matched_weight >= len(meaningful_anchors) * 0.6 and meaningful_anchor_count > 0):') > 1:
    # Remove the second occurrence (the duplicate)
    first_pos = content.find('        elif meaningful_anchor_count >= max(1, len(meaningful_anchors) * 0.6) or (matched_weight >= len(meaningful_anchors) * 0.6 and meaningful_anchor_count > 0):')
    second_pos = content.find('        elif meaningful_anchor_count >= max(1, len(meaningful_anchors) * 0.6) or (matched_weight >= len(meaningful_anchors) * 0.6 and meaningful_anchor_count > 0):', first_pos + 1)
    
    if second_pos != -1:
        # Remove the duplicate block (including the following lines up to the next def)
        # Find the end of the duplicate block
        duplicate_start = second_pos
        duplicate_end = content.find('\n\n', second_pos) + 2  # Include the blank line after
        if duplicate_end <= 0:
            duplicate_end = len(content)
        
        new_content = content[:second_pos] + content[duplicate_end:]
        
        with open('interviewer/judge.py', 'w') as f:
            f.write(new_content)
        print('Fixed!')
    else:
        print('Could not find duplicate')
else:
    print('No duplicate found')