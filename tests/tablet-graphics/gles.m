// SPDX-License-Identifier: BSD-2-Clause-Patent
// Call from a test app on its own worker thread, once for ES 2 and once for ES 3.
// The offscreen surface is deliberately separate from the device framebuffer.
#import <OpenGLES/EAGL.h>
#import <OpenGLES/ES3/gl.h>

BOOL ShengCheckGLES(EAGLRenderingAPI api) {
    @autoreleasepool {
        EAGLContext *previous = EAGLContext.currentContext;
        EAGLContext *context = [[EAGLContext alloc] initWithAPI:api];
        if (!context || ![EAGLContext setCurrentContext:context]) return NO;
        GLuint target = 0, image = 0;
        glGenFramebuffers(1, &target);
        glBindFramebuffer(GL_FRAMEBUFFER, target);
        glGenRenderbuffers(1, &image);
        glBindRenderbuffer(GL_RENDERBUFFER, image);
        glRenderbufferStorage(GL_RENDERBUFFER, GL_RGBA4, 4, 4);
        glFramebufferRenderbuffer(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_RENDERBUFFER, image);
        BOOL ok = glCheckFramebufferStatus(GL_FRAMEBUFFER) == GL_FRAMEBUFFER_COMPLETE;
        if (ok) {
            glClearColor(0, 1, 0, 1);
            glClear(GL_COLOR_BUFFER_BIT);
            GLubyte px[4] = {0};
            glReadPixels(1, 1, 1, 1, GL_RGBA, GL_UNSIGNED_BYTE, px);
            ok = glGetError() == GL_NO_ERROR && px[0] == 0 && px[1] == 255 && px[2] == 0 && px[3] == 255;
        }
        glDeleteRenderbuffers(1, &image);
        glDeleteFramebuffers(1, &target);
        return [EAGLContext setCurrentContext:previous] && ok;
    }
}
