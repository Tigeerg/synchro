(function () {
  var message = document.getElementById('boot-message')

  function fail(text) {
    if (!message) {
      return
    }
    message.textContent = text
    message.setAttribute('data-error', '1')
    message.style.color = '#fca5a5'
  }

  window.addEventListener(
    'error',
    function (event) {
      if (event && event.message) {
        fail('Ошибка загрузки: ' + event.message)
      }
    },
    true,
  )

  window.addEventListener('unhandledrejection', function (event) {
    var reason = event && event.reason
    var text = reason && reason.message ? reason.message : String(reason || 'неизвестная ошибка')
    fail('Ошибка: ' + text)
  })

  window.setTimeout(function () {
    if (document.getElementById('boot-screen')) {
      fail(
        'Приложение не загрузилось. Обновите страницу или откройте сайт в Chrome, Edge или Safari. ' +
          'Если ошибка повторяется, проверьте, не блокирует ли браузер JavaScript.',
      )
    }
  }, 12000)
})()
