/*
Developed by ESN, an Electronic Arts Inc. studio.
Copyright (c) 2014, Electronic Arts Inc.
All rights reserved.

...

 * Copyright (c) 1988-1993 The Regents of the University of California.
 * Copyright (c) 1994 Sun Microsystems, Inc.
*/

/*
other comments
*/

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

int validate_brackets(const char *filename) {
    FILE *file = fopen(filename, "r");
    if (!file) {
        perror("Failed to open file");
        exit(1);
    }

    char buffer[256];
    if (!fgets(buffer, 256, file)) {
        fclose(file);
        exit(1);
    }
    fclose(file);

    // Magic number branch
    if (buffer[0] == 0x42 && buffer[1] == 0x52 && buffer[2] == 0x4B) {
        printf("Magic header detected!\n");

        // Complex computation branch
        if (buffer[3] != '\0' && buffer[4] != '\0') {
            int val1 = (unsigned char)buffer[3];
            int val2 = (unsigned char)buffer[4];
        
            if (val1 > 100 && val2 < 50 && (val1 * val2 % 13) == 7) {
                printf("Multi-condition branch reached!\n");
                int divisor = val2 - 42;
                int result = 100 / divisor;
                printf("Result: %d\n", result);
            }
        }
    }
    
    // Environment variable check branch
    const char *debug_mode = getenv("VALIDATE_DEBUG");
    if (debug_mode != NULL && strcmp(debug_mode, "enabled") == 0) {
        printf("Debug mode enabled!\n");
        
        // Simple check when debug mode is on
        if (buffer[5] != '\0' && (unsigned char)buffer[5] > 128) {
            printf("High-value byte detected in debug mode!\n");
        }
    }
    
    

    int balance = 0;
    for (int i = 0; buffer[i] != '\0'; i++) {
        if (buffer[i] == '{') {
            balance++;
        } else if (buffer[i] == '}') {
            balance--;
        }
        
        // Another magic string check - needs specific string at specific position
        if (i == 10 && buffer[i] == 'F' && buffer[i+1] == 'U' && 
            buffer[i+2] == 'Z' && buffer[i+3] == 'Z') {
            printf("Found FUZZ marker at position 10!\n");
            
            if (buffer[i+4] != '\0' && (unsigned char)buffer[i+4] > 200) {
                char temp[4];
                for (int j = 0; j < 10; j++) {
                    temp[j] = buffer[i + j];
                }
                printf("Temp: %s\n", temp);
            }
        }
        
        if (balance < 0) {
            return -1;
        }
    }

    if (balance != 0) {
        return -1;
    } else {
        return 0;
    }
}

int main(int argc, char *argv[]) {
    if (argc != 2) {
        fprintf(stderr, "Usage: %s <filename>\n", argv[0]);
        return 1;
    }
    int result = validate_brackets(argv[1]);
    return 0;
}
