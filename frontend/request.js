/* Shared request lifecycle. Never automatically retry account changes or orders. */
(function (root) {
  'use strict';
  root.ZukunftRequest = async function (url, options, settings) {
    options = options || {};
    settings = settings || {};
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), settings.timeout || 75000);
    const slow = settings.onSlow ? setTimeout(settings.onSlow, 4000) : null;
    try {
      const response = await fetch(url, {...options, cache:'no-store', signal:controller.signal});
      const data = await response.json();
      if (!response.ok) {
        const error = new Error(data.error || 'The request could not be completed. Please try again.');
        error.status = response.status;
        throw error;
      }
      return data;
    } catch (error) {
      if (error.name === 'AbortError') throw new Error('The service took too long to respond. Please try again.');
      if (error instanceof TypeError || error.name === 'SyntaxError') throw new Error('Unable to reach the service. Check your connection and try again.');
      throw error;
    } finally {
      clearTimeout(timer);
      clearTimeout(slow);
    }
  };
})(globalThis);
